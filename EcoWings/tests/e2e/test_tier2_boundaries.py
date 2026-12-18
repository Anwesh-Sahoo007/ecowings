"""Tier 2 E2E Boundary, Corner & Negative Tests (86 tests across F1.1 - F5.2)."""

from __future__ import annotations

import http.client
import json
import math
import re
import time
import unittest
import urllib.parse

from tests.e2e.harness import (
    CLEAN_ROUTES,
    EcoWingsServer,
    HTML_ALIAS_ROUTES,
    MockSensorServer,
    PRESETS,
    PROJECT_ROOT,
    extract_json_records,
    inspect_sqlite_db,
    make_booking_payload,
    make_soil_payload,
    parse_html,
    read_json_mirror,
    read_json_mirror_raw,
)


def _normalize_internal_link(href: str) -> str | None:
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
        return None
    if href.startswith("http://") or href.startswith("https://"):
        return None
    path = href.split("#", 1)[0]
    if not path:
        return None
    return path if path.startswith("/") else "/" + path.lstrip("./")


def _record_count(data_dir, db_name: str, preferred_keys: tuple[str, ...]) -> int:
    json_path = data_dir / f"{db_name}.json"
    if not json_path.is_file():
        return 0
    return len(extract_json_records(read_json_mirror(data_dir, db_name), preferred_keys))


class TestT2F1_1VisualDesignBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f1_1_unknown_route_returns_404_not_500(self) -> None:
        res = self.server.client().get("/nonexistent-route-xyz")
        self.assertEqual(res.status, 404)
        self.assertNotIn("Traceback", res.text)

    def test_f1_1_unknown_static_asset_returns_404(self) -> None:
        client = self.server.client()
        for path in ("/css/missing.css", "/js/missing.js"):
            with self.subTest(path=path):
                res = client.get(path)
                self.assertEqual(res.status, 404)

    def test_f1_1_path_traversal_blocked(self) -> None:
        for raw_path in ("/../../app.py", "/%2e%2e/app.py", "/frontend/../../app.py"):
            with self.subTest(raw_path=raw_path):
                conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
                try:
                    conn.request("GET", raw_path)
                    resp = conn.getresponse()
                    body = resp.read().decode("utf-8", errors="replace")
                    self.assertIn(resp.status, (400, 403, 404))
                    self.assertNotIn("ECOWINGS_PORT", body)
                    self.assertNotIn("ThreadingHTTPServer", body)
                finally:
                    conn.close()

    def test_f1_1_unsupported_http_methods_on_pages(self) -> None:
        client = self.server.client()
        for method, path in (("POST", "/"), ("DELETE", "/booking"), ("PUT", "/forum")):
            with self.subTest(method=method, path=path):
                res = client.request(method, path, body={} if method != "DELETE" else None)
                self.assertIn(res.status, (400, 404, 405))
        self.assertEqual(client.get("/api/health").status, 200)

    def test_f1_1_html_extension_aliases_parity(self) -> None:
        client = self.server.client()
        for clean, alias in zip(CLEAN_ROUTES, HTML_ALIAS_ROUTES):
            with self.subTest(clean=clean, alias=alias):
                r_clean = client.get(clean)
                r_alias = client.get(alias)
                self.assertEqual(r_clean.status, 200)
                self.assertEqual(r_alias.status, 200)
                self.assertIn("text/html", r_alias.header("Content-Type").lower())
                self.assertEqual(r_alias.text, r_clean.text)


class TestT2F1_2LandingBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f1_2_no_placeholder_or_error_tokens(self) -> None:
        res = self.server.client().get("/")
        self.assertEqual(res.status, 200)
        visible = parse_html(res.text).visible_text
        for bad in ("undefined", "NaN", "Traceback", "TODO", "Lorem ipsum"):
            self.assertNotIn(bad, visible)

    def test_f1_2_strict_utf8_no_replacement_char(self) -> None:
        res = self.server.client().get("/")
        self.assertEqual(res.status, 200)
        decoded = res.raw.decode("utf-8", errors="strict")
        self.assertNotIn("\ufffd", decoded)

    def test_f1_2_query_string_on_landing_ignored_cleanly(self) -> None:
        res = self.server.client().get("/?utm_source=test&ref=farmer")
        self.assertEqual(res.status, 200)
        self.assertIn("EcoWings", res.text)

    def test_f1_2_wildcard_accept_header(self) -> None:
        res = self.server.client().get("/", headers={"Accept": "*/*"})
        self.assertEqual(res.status, 200)
        self.assertIn("text/html", res.header("Content-Type").lower())

    def test_f1_2_all_internal_links_resolve_200(self) -> None:
        client = self.server.client()
        res = client.get("/")
        self.assertEqual(res.status, 200)
        links = parse_html(res.text).links
        checked = 0
        for href in links:
            target = _normalize_internal_link(href)
            if target:
                checked += 1
                sub = client.get(target)
                self.assertEqual(sub.status, 200, f"Internal link {target} returned {sub.status}")
        self.assertGreater(checked, 0)


class TestT2F1_3VisionDocBoundaries(unittest.TestCase):
    DOC_PATH = PROJECT_ROOT / "VISION_AND_MISSION.md"
    TECH_PATH = PROJECT_ROOT / "TECHNOLOGIES.md"
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f1_3_no_placeholders_in_vision_md(self) -> None:
        lower = self.DOC_PATH.read_text(encoding="utf-8").lower()
        for bad in ("todo", "tbd", "fixme", "lorem ipsum"):
            self.assertNotIn(bad, lower)

    def test_f1_3_not_inside_data_or_tests_dir(self) -> None:
        self.assertTrue(self.DOC_PATH.is_file())
        self.assertFalse((PROJECT_ROOT / "data" / "VISION_AND_MISSION.md").exists())
        self.assertFalse((PROJECT_ROOT / "tests" / "VISION_AND_MISSION.md").exists())

    def test_f1_3_separate_file_from_technologies_md(self) -> None:
        self.assertNotEqual(self.DOC_PATH.resolve(), self.TECH_PATH.resolve())
        self.assertNotEqual(
            self.DOC_PATH.read_text(encoding="utf-8"),
            self.TECH_PATH.read_text(encoding="utf-8"),
        )

    def test_f1_3_no_nul_bytes_and_balanced_fences(self) -> None:
        raw = self.DOC_PATH.read_bytes()
        self.assertNotIn(b"\x00", raw)
        text = raw.decode("utf-8", errors="strict")
        self.assertEqual(text.count("```") % 2, 0)

    def test_f1_3_not_mutable_via_http(self) -> None:
        before = self.DOC_PATH.read_text(encoding="utf-8")
        client = self.server.client()
        for method in ("PUT", "DELETE"):
            res = client.request(method, "/VISION_AND_MISSION.md", body="tampered" if method == "PUT" else None)
            self.assertIn(res.status, (403, 404, 405))
        self.assertEqual(self.DOC_PATH.read_text(encoding="utf-8"), before)


class TestT2F1_4TechnologiesDocBoundaries(unittest.TestCase):
    DOC_PATH = PROJECT_ROOT / "TECHNOLOGIES.md"
    VISION_PATH = PROJECT_ROOT / "VISION_AND_MISSION.md"
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f1_4_no_placeholders_in_technologies_md(self) -> None:
        lower = self.DOC_PATH.read_text(encoding="utf-8").lower()
        for bad in ("todo", "tbd", "fixme", "lorem ipsum"):
            self.assertNotIn(bad, lower)

    def test_f1_4_valid_utf8_no_nul_balanced_fences(self) -> None:
        raw = self.DOC_PATH.read_bytes()
        self.assertNotIn(b"\x00", raw)
        text = raw.decode("utf-8", errors="strict")
        self.assertNotIn("\ufffd", text)
        self.assertEqual(text.count("```") % 2, 0)

    def test_f1_4_distinct_from_vision_md(self) -> None:
        self.assertNotEqual(self.DOC_PATH.resolve(), self.VISION_PATH.resolve())
        self.assertNotEqual(
            self.DOC_PATH.read_text(encoding="utf-8"),
            self.VISION_PATH.read_text(encoding="utf-8"),
        )

    def test_f1_4_documents_testing_or_verification(self) -> None:
        lower = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertTrue("unittest" in lower or "test" in lower or "verification" in lower)

    def test_f1_4_not_mutable_via_http(self) -> None:
        before = self.DOC_PATH.read_text(encoding="utf-8")
        client = self.server.client()
        for method in ("POST", "PUT"):
            res = client.request(method, "/TECHNOLOGIES.md", body="tampered")
            self.assertIn(res.status, (403, 404, 405))
        self.assertEqual(self.DOC_PATH.read_text(encoding="utf-8"), before)


class TestT2F2_1ChannelBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_1_all_37_channel_ids_unique_nonempty(self) -> None:
        channels = self.server.client().get("/api/forum/channels").json["channels"]
        ids = [c["id"] for c in channels]
        names = [c["name"] for c in channels]
        self.assertEqual(len(channels), 37)
        self.assertTrue(all(isinstance(i, str) and i.strip() for i in ids))
        self.assertEqual(len(set(ids)), 37)
        self.assertEqual(len(set(names)), 37)
        self.assertTrue(all(isinstance(c["postCount"], int) and c["postCount"] >= 0 for c in channels))

    def test_f2_1_invalid_channel_post_400(self) -> None:
        res = self.server.client().post(
            "/api/forum/posts",
            {
                "channelId": "atlantis-state",
                "title": "Invalid channel",
                "body": "Should fail",
                "language": "en",
            },
        )
        self.assertEqual(res.status, 400)
        self.assertTrue(res.json.get("error"))

    def test_f2_1_empty_or_missing_channel_post_400(self) -> None:
        client = self.server.client()
        for payload in (
            {"channelId": "", "title": "T", "body": "B", "language": "en"},
            {"title": "T", "body": "B", "language": "en"},
        ):
            with self.subTest(payload=payload):
                res = client.post("/api/forum/posts", payload)
                self.assertEqual(res.status, 400)

    def test_f2_1_unknown_channel_query_no_500(self) -> None:
        res = self.server.client().get("/api/forum/posts?channel=unknown-ut")
        self.assertIn(res.status, (200, 400, 404))
        if res.status == 200:
            self.assertEqual(res.json.get("posts"), [])

    def test_f2_1_channel_isolation_no_cross_leak(self) -> None:
        client = self.server.client()
        unique_title = "MaharashtraIsolationToken-9842"
        post_res = client.post(
            "/api/forum/posts",
            {
                "channelId": "maharashtra",
                "title": unique_title,
                "body": "Channel isolation check",
                "language": "en",
                "cropTag": "Cotton",
            },
        )
        self.assertEqual(post_res.status, 201)
        mh_posts = client.get("/api/forum/posts?channel=maharashtra").json["posts"]
        pb_posts = client.get("/api/forum/posts?channel=punjab").json["posts"]
        pi_posts = client.get("/api/forum/posts?channel=pan-india").json["posts"]
        self.assertTrue(any(p["title"] == unique_title for p in mh_posts))
        self.assertFalse(any(p["title"] == unique_title for p in pb_posts))
        self.assertFalse(any(p["title"] == unique_title for p in pi_posts))


class TestT2F2_2PostAndReplyBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_2_empty_and_whitespace_title_400(self) -> None:
        client = self.server.client()
        for bad_title in ("", "   \t "):
            res = client.post(
                "/api/forum/posts",
                {"channelId": "pan-india", "title": bad_title, "body": "Valid body", "language": "en"},
            )
            self.assertEqual(res.status, 400)

    def test_f2_2_empty_and_whitespace_body_400(self) -> None:
        client = self.server.client()
        for bad_body in ("", " \n  "):
            res = client.post(
                "/api/forum/posts",
                {"channelId": "pan-india", "title": "Valid title", "body": bad_body, "language": "en"},
            )
            self.assertEqual(res.status, 400)

    def test_f2_2_empty_reply_body_400(self) -> None:
        client = self.server.client()
        post_id = client.post(
            "/api/forum/posts",
            {"channelId": "pan-india", "title": "Parent post", "body": "Parent body", "language": "en"},
        ).json["post"]["id"]
        for bad_reply in ("", "   "):
            res = client.post(f"/api/forum/posts/{post_id}/replies", {"body": bad_reply, "language": "en"})
            self.assertEqual(res.status, 400)

    def test_f2_2_reply_nonexistent_post_404(self) -> None:
        res = self.server.client().post(
            "/api/forum/posts/does-not-exist-999/replies",
            {"body": "Reply to nobody", "language": "en"},
        )
        self.assertEqual(res.status, 404)
        self.assertTrue(res.json.get("error"))

    def test_f2_2_special_punctuation_long_hindi_and_bad_json(self) -> None:
        client = self.server.client()
        special = "pH < 5.5 & EC > 2.0? 'Test' — ₹1,200!"
        r1 = client.post(
            "/api/forum/posts",
            {"channelId": "pan-india", "title": special, "body": special, "language": "en"},
        )
        self.assertEqual(r1.status, 201)
        self.assertEqual(r1.json["post"]["title"], special)

        long_hi = ("धान की खेती में संतुलित खाद प्रबंधन। " * 45).strip()
        r2 = client.post(
            "/api/forum/posts",
            {"channelId": "uttar-pradesh", "title": "दीर्घ हिंदी परीक्षण", "body": long_hi, "language": "hi"},
        )
        self.assertIn(r2.status, (201, 400))
        if r2.status == 201:
            self.assertEqual(r2.json["post"]["body"], long_hi)

        r3 = client.post("/api/forum/posts", "{bad")
        self.assertEqual(r3.status, 400)


class TestT2F2_3SeedBoundaries(unittest.TestCase):
    def test_f2_3_seed_hindi_no_mojibake(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            for ch in client.get("/api/forum/channels").json["channels"]:
                if ch["postCount"] > 0:
                    for post in client.get(f"/api/forum/posts?channel={ch['id']}").json["posts"]:
                        self.assertNotIn("\ufffd", post["title"])
                        self.assertNotIn("\ufffd", post["body"])
                        for rep in post.get("replies", []):
                            self.assertNotIn("\ufffd", rep["body"])

    def test_f2_3_no_duplicate_seed_ids_or_titles(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            seen_ids: set[str] = set()
            for ch in client.get("/api/forum/channels").json["channels"]:
                if ch["postCount"] > 0:
                    posts = client.get(f"/api/forum/posts?channel={ch['id']}").json["posts"]
                    titles = [p["title"] for p in posts]
                    self.assertEqual(len(titles), len(set(titles)))
                    for p in posts:
                        self.assertNotIn(p["id"], seen_ids)
                        seen_ids.add(p["id"])

    def test_f2_3_seed_present_in_forum_json_on_startup(self) -> None:
        with EcoWingsServer() as srv:
            raw = read_json_mirror_raw(srv.data_dir, "forum")
            parsed = json.loads(raw)
            records = extract_json_records(parsed, ("posts", "threads"))
            self.assertGreater(len(records), 0)

    def test_f2_3_seeding_isolated_from_bookings_and_soil(self) -> None:
        with EcoWingsServer() as srv:
            self.assertEqual(_record_count(srv.data_dir, "bookings", ("bookings",)), 0)
            self.assertEqual(_record_count(srv.data_dir, "soil_analytics", ("records",)), 0)

    def test_f2_3_reply_to_seed_thread_preserves_seed_replies(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            target_post = None
            for ch in client.get("/api/forum/channels").json["channels"]:
                if ch["postCount"] > 0:
                    for post in client.get(f"/api/forum/posts?channel={ch['id']}").json["posts"]:
                        if len(post.get("replies", [])) >= 1:
                            target_post = (ch["id"], post)
                            break
                if target_post:
                    break
            self.assertIsNotNone(target_post)
            ch_id, post = target_post
            orig_bodies = [r["body"] for r in post["replies"]]
            new_reply = "Additional seeded-thread reply check."
            res = client.post(f"/api/forum/posts/{post['id']}/replies", {"body": new_reply, "language": "en"})
            self.assertEqual(res.status, 201)
            refreshed = next(
                p for p in client.get(f"/api/forum/posts?channel={ch_id}").json["posts"] if p["id"] == post["id"]
            )
            refreshed_bodies = [r["body"] for r in refreshed["replies"]]
            for body in orig_bodies:
                self.assertIn(body, refreshed_bodies)
            self.assertIn(new_reply, refreshed_bodies)


class TestT2F2_4ForumSearchAndIsolationBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_4_search_no_matches_returns_empty(self) -> None:
        res = self.server.client().get("/api/forum/posts?channel=pan-india&q=zzzzNoMatch999")
        self.assertEqual(res.status, 200)
        self.assertEqual(res.json["posts"], [])

    def test_f2_4_search_case_insensitive_english(self) -> None:
        client = self.server.client()
        token = "CaseInsensitiveWheatProbe"
        client.post(
            "/api/forum/posts",
            {"channelId": "pan-india", "title": token, "body": "Wheat crop test", "language": "en"},
        )
        for q in (token.lower(), token.upper()):
            res = client.get(f"/api/forum/posts?channel=pan-india&q={q}")
            self.assertEqual(res.status, 200)
            self.assertTrue(any(p["title"] == token for p in res.json["posts"]))

    def test_f2_4_unknown_role_filter_returns_empty_no_500(self) -> None:
        res = self.server.client().get("/api/forum/posts?channel=pan-india&role=astronaut")
        self.assertIn(res.status, (200, 400))
        if res.status == 200:
            self.assertEqual(res.json["posts"], [])

    def test_f2_4_forum_write_db_isolation(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            pre_b = _record_count(srv.data_dir, "bookings", ("bookings",))
            pre_s = _record_count(srv.data_dir, "soil_analytics", ("records",))
            for idx in range(2):
                p = client.post(
                    "/api/forum/posts",
                    {"channelId": "pan-india", "title": f"Isolation {idx}", "body": "Body", "language": "en"},
                )
                self.assertEqual(p.status, 201)
                pid = p.json["post"]["id"]
                self.assertEqual(
                    client.post(f"/api/forum/posts/{pid}/replies", {"body": "Reply", "language": "en"}).status,
                    201,
                )
            self.assertEqual(_record_count(srv.data_dir, "bookings", ("bookings",)), pre_b)
            self.assertEqual(_record_count(srv.data_dir, "soil_analytics", ("records",)), pre_s)

    def test_f2_4_sql_injection_probe_in_search(self) -> None:
        client = self.server.client()
        res = client.get("/api/forum/posts?channel=pan-india&q=%27%20OR%20%271%27%3D%271")
        self.assertEqual(res.status, 200)
        self.assertEqual(res.json["posts"], [])
        self.assertEqual(client.get("/api/health").status, 200)


class TestT2F3_1BookingValidationBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f3_1_invalid_indian_phone_numbers_400(self) -> None:
        client = self.server.client()
        for bad_phone in ("1234567890", "5999999999", "99999", "+919876543210", "98765432101", "98765abcde"):
            with self.subTest(phone=bad_phone):
                res = client.post("/api/bookings", make_booking_payload(phone=bad_phone))
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))

    def test_f3_1_invalid_indian_pincodes_400(self) -> None:
        client = self.server.client()
        for bad_pin in ("011001", "12345", "1234567", "11000A", ""):
            with self.subTest(pincode=bad_pin):
                res = client.post("/api/bookings", make_booking_payload(pincode=bad_pin))
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))

    def test_f3_1_zero_negative_nonnumeric_land_area_400(self) -> None:
        client = self.server.client()
        for bad_area in (0, -2.5, "invalid"):
            with self.subTest(landAreaAcres=bad_area):
                res = client.post("/api/bookings", make_booking_payload(landAreaAcres=bad_area))
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))

    def test_f3_1_invalid_service_type_400(self) -> None:
        client = self.server.client()
        for bad_svc in ("aerial_carpet", "", None):
            with self.subTest(serviceType=bad_svc):
                res = client.post("/api/bookings", make_booking_payload(serviceType=bad_svc))
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))

    def test_f3_1_invalid_email_and_missing_required_fields_400(self) -> None:
        client = self.server.client()
        for bad_email in ("bad-email", "a@"):
            with self.subTest(email=bad_email):
                res = client.post("/api/bookings", make_booking_payload(email=bad_email))
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))
        for missing_field in ("fullName", "state", "district", "village"):
            with self.subTest(missing_field=missing_field):
                payload = make_booking_payload()
                payload.pop(missing_field)
                res = client.post("/api/bookings", payload)
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))


class TestT2F3_2BookingDbIsolationBoundaries(unittest.TestCase):
    def test_f3_2_booking_write_isolated_from_soil_and_forum(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            pre_soil = _record_count(srv.data_dir, "soil_analytics", ("records",))
            pre_forum = _record_count(srv.data_dir, "forum", ("posts", "threads"))
            self.assertEqual(client.post("/api/bookings", make_booking_payload()).status, 201)
            self.assertEqual(client.post("/api/bookings", make_booking_payload()).status, 201)
            self.assertEqual(_record_count(srv.data_dir, "soil_analytics", ("records",)), pre_soil)
            self.assertEqual(_record_count(srv.data_dir, "forum", ("posts", "threads")), pre_forum)

    def test_f3_2_sqlite_journal_mode_is_delete(self) -> None:
        with EcoWingsServer() as srv:
            srv.client().post("/api/bookings", make_booking_payload())
            info = inspect_sqlite_db(srv.data_dir, "bookings")
            self.assertEqual(info["journal_mode"], "delete")

    def test_f3_2_failed_booking_validation_writes_nothing(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            pre = _record_count(srv.data_dir, "bookings", ("bookings",))
            bad = client.post("/api/bookings", make_booking_payload(phone="1234567890"))
            self.assertEqual(bad.status, 400)
            self.assertEqual(_record_count(srv.data_dir, "bookings", ("bookings",)), pre)

    def test_f3_2_multiple_bookings_have_unique_ids(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            ids = []
            for idx in range(5):
                res = client.post("/api/bookings", make_booking_payload(fullName=f"Farmer {idx}"))
                self.assertEqual(res.status, 201)
                ids.append(res.json["bookingId"])
            self.assertEqual(len(set(ids)), 5)
            records = extract_json_records(read_json_mirror(srv.data_dir, "bookings"), ("bookings",))
            self.assertEqual(len(records), 5)

    def test_f3_2_bookings_db_physically_separate_files(self) -> None:
        with EcoWingsServer() as srv:
            bid = srv.client().post("/api/bookings", make_booking_payload()).json["bookingId"]
            for name in ("bookings", "soil_analytics", "forum"):
                self.assertTrue((srv.data_dir / f"{name}.db").is_file())
                self.assertTrue((srv.data_dir / f"{name}.json").is_file())
            self.assertIn(bid, read_json_mirror_raw(srv.data_dir, "bookings"))
            self.assertNotIn(bid, read_json_mirror_raw(srv.data_dir, "soil_analytics"))
            self.assertNotIn(bid, read_json_mirror_raw(srv.data_dir, "forum"))


class TestT2F3_3AdminBookingBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f3_3_unauthenticated_get_admin_bookings_401(self) -> None:
        res = self.server.client().get("/api/admin/bookings")
        self.assertEqual(res.status, 401)
        self.assertEqual(res.json.get("error"), "Authentication required")

    def test_f3_3_farmer_and_expert_get_admin_bookings_403(self) -> None:
        for role in ("farmer", "expert"):
            with self.subTest(role=role):
                c = self.server.client()
                c.login_preset(role)
                res = c.get("/api/admin/bookings")
                self.assertEqual(res.status, 403)
                self.assertEqual(res.json.get("error"), "Admin/CRM access required")

    def test_f3_3_non_admin_patch_booking_blocked(self) -> None:
        pub = self.server.client()
        bid = pub.post("/api/bookings", make_booking_payload()).json["bookingId"]
        r_unauth = pub.patch(f"/api/admin/bookings/{bid}", {"status": "Confirmed"})
        self.assertEqual(r_unauth.status, 401)
        farmer = self.server.client()
        farmer.login_preset("farmer")
        r_farmer = farmer.patch(f"/api/admin/bookings/{bid}", {"status": "Confirmed"})
        self.assertEqual(r_farmer.status, 403)
        admin = self.server.client()
        admin.login_preset("admin")
        found = next(
            b for b in admin.get("/api/admin/bookings").json["bookings"] if (b.get("bookingId") or b.get("id")) == bid
        )
        self.assertEqual(found["status"], "Pending")

    def test_f3_3_admin_patch_invalid_status_400(self) -> None:
        bid = self.server.client().post("/api/bookings", make_booking_payload()).json["bookingId"]
        admin = self.server.client()
        admin.login_preset("admin")
        res = admin.patch(f"/api/admin/bookings/{bid}", {"status": "ShippedByDrone"})
        self.assertEqual(res.status, 400)
        self.assertTrue(res.json.get("error"))

    def test_f3_3_admin_patch_nonexistent_booking_404(self) -> None:
        admin = self.server.client()
        admin.login_preset("admin")
        res = admin.patch("/api/admin/bookings/EW-BK-NOPE-999", {"status": "Contacted"})
        self.assertEqual(res.status, 404)
        self.assertTrue(res.json.get("error"))


class TestT2F4_1SoilInputBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()
        cls.meta = cls.server.client().get("/api/soil/metadata").json

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f4_1_sensor_fallback_when_url_unreachable(self) -> None:
        with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": "http://127.0.0.1:9/sensor"}) as srv:
            res = srv.client().get("/api/soil/sensor-reading")
            self.assertEqual(res.status, 200)
            self.assertEqual(res.json["source"], "simulated")
            self.assertTrue(res.json["remoteConfigured"])
            self.assertTrue(res.json.get("sensorNote"))
            self.assertIn("nitrogen", res.json["reading"])

    def test_f4_1_sensor_fallback_when_remote_500_or_bad_json(self) -> None:
        with MockSensorServer(status=500, payload={"error": "sensor down"}) as mock:
            with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": mock.url}) as srv:
                r1 = srv.client().get("/api/soil/sensor-reading")
                self.assertEqual(r1.status, 200)
                self.assertEqual(r1.json["source"], "simulated")
                mock.set_response(status=200, raw_body=b"{invalid-json")
                r2 = srv.client().get("/api/soil/sensor-reading")
                self.assertEqual(r2.status, 200)
                self.assertEqual(r2.json["source"], "simulated")

    def test_f4_1_sensor_fallback_when_remote_times_out(self) -> None:
        with MockSensorServer(delay=2.5) as mock:
            with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": mock.url}) as srv:
                t0 = time.monotonic()
                res = srv.client().get("/api/soil/sensor-reading", timeout=10.0)
                elapsed = time.monotonic() - t0
                self.assertEqual(res.status, 200)
                self.assertEqual(res.json["source"], "simulated")
                self.assertTrue(res.json["remoteConfigured"])
                self.assertTrue(res.json.get("sensorNote"))
                self.assertIn("nitrogen", res.json["reading"])
                self.assertLessEqual(elapsed, 2.4)

    def test_f4_1_manual_analyze_zero_or_negative_area_400(self) -> None:
        client = self.server.client()
        for bad_area in (0, -1.5):
            with self.subTest(area=bad_area):
                res = client.post("/api/soil/analyze", make_soil_payload(self.meta, area=bad_area))
                self.assertEqual(res.status, 400)
                self.assertTrue(res.json.get("error"))

    def test_f4_1_manual_analyze_negative_npk_or_invalid_ph_400(self) -> None:
        client = self.server.client()
        invalid_cases = [
            {"nitrogen": -10},
            {"phosphorus": -1},
            {"potassium": -5},
            {"ph": -0.5},
            {"ph": 15.5},
            {"ec": -1},
        ]
        for override in invalid_cases:
            with self.subTest(override=override):
                res = client.post("/api/soil/analyze", make_soil_payload(self.meta, **override))
                self.assertEqual(res.status, 400)

    def test_f4_1_manual_analyze_unknown_crop_or_soil_type_400(self) -> None:
        client = self.server.client()
        for override in ({"targetCrop": "UnknownCrop"}, {"soilType": "UnknownSoil"}):
            with self.subTest(override=override):
                res = client.post("/api/soil/analyze", make_soil_payload(self.meta, **override))
                self.assertEqual(res.status, 400)


class TestT2F4_2SoilSafeLimitBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()
        cls.meta = cls.server.client().get("/api/soil/metadata").json

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f4_2_acidic_boundary_ph_below_5_5(self) -> None:
        client = self.server.client()
        r_acid = client.post("/api/soil/analyze", make_soil_payload(self.meta, ph=5.4)).json
        r_opt = client.post("/api/soil/analyze", make_soil_payload(self.meta, ph=6.5)).json

        def _ph_status(res_json: dict) -> str:
            for item in res_json["safeLimitsComparison"]:
                param = str(item.get("parameter") or item.get("key") or item.get("id") or "").strip().lower()
                label = str(item.get("label", "")).lower()
                if param == "ph" or re.search(r"\bph\b", label):
                    return str(item["status"]).lower()
            return ""

        acid_st = _ph_status(r_acid)
        opt_st = _ph_status(r_opt)
        self.assertTrue("acid" in acid_st or "low" in acid_st)
        self.assertNotIn("optimal", acid_st)
        self.assertTrue("optimal" in opt_st or "safe" in opt_st)

    def test_f4_2_alkaline_saline_boundary_ph_above_8_2_and_high_ec(self) -> None:
        client = self.server.client()
        for ec_val in (2.5, 4.5):
            res = client.post("/api/soil/analyze", make_soil_payload(self.meta, ph=8.6, ec=ec_val))
            self.assertEqual(res.status, 200)
            joined = json.dumps(res.json["safeLimitsComparison"], ensure_ascii=False).lower()
            self.assertTrue("alkaline" in joined or "high" in joined)
            self.assertTrue("saline" in joined or "high" in joined)

    def test_f4_2_extreme_moisture_humidity_temperature_flagged(self) -> None:
        client = self.server.client()
        for overrides in (
            {"moisture": 5, "humidity": 10, "temperature": 2},
            {"moisture": 98, "humidity": 98, "temperature": 49},
        ):
            res = client.post("/api/soil/analyze", make_soil_payload(self.meta, **overrides))
            self.assertEqual(res.status, 200)
            for pname in ("moisture", "humidity", "temperature"):
                item = next(
                    i
                    for i in res.json["safeLimitsComparison"]
                    if (
                        str(i.get("parameter") or i.get("key") or i.get("id") or "").strip().lower() == pname
                        or re.search(rf"\b{pname}\b", str(i.get("label", "")).lower())
                    )
                )
                self.assertNotIn("optimal", str(item["status"]).lower())

    def test_f4_2_zero_npk_and_zero_ec_no_div_by_zero(self) -> None:
        res = self.server.client().post(
            "/api/soil/analyze",
            make_soil_payload(self.meta, nitrogen=0, phosphorus=0, potassium=0, ec=0, ph=6.8),
        )
        self.assertEqual(res.status, 200)
        self.assertNotIn("NaN", res.text)
        joined = json.dumps(res.json["safeLimitsComparison"]).lower()
        self.assertIn("low", joined)

    def test_f4_2_dashboard_html_renders_8_params_and_icar(self) -> None:
        res = self.server.client().get("/soil-dashboard")
        self.assertEqual(res.status, 200)
        lower = res.text.lower()
        for kw in ("npk", "moisture", "humidity", "temperature", "icar"):
            self.assertIn(kw, lower)
        self.assertRegex(lower, r"\bph\b")
        self.assertTrue("conductivity" in lower or bool(re.search(r"\bec\b", lower)))


class TestT2F4_3FertilizerMathBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()
        cls.meta = cls.server.client().get("/api/soil/metadata").json

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f4_3_high_npk_clamps_urea_dap_mop_to_zero(self) -> None:
        res = self.server.client().post(
            "/api/soil/analyze",
            make_soil_payload(self.meta, nitrogen=650, phosphorus=80, potassium=450, ph=6.8, ec=0.4, area=2.0),
        )
        self.assertEqual(res.status, 200)
        fert = res.json["recommendations"]["fertilizers"]
        for key in ("ureaKg", "ureaBags45kg", "dapKg", "dapBags50kg", "mopKg", "mopBags50kg"):
            self.assertEqual(fert[key], 0)
        self.assertGreater(fert["reductionPercent"], 0)

    def test_f4_3_acidic_soil_ph_below_5_5_recommends_lime(self) -> None:
        res = self.server.client().post(
            "/api/soil/analyze",
            make_soil_payload(self.meta, ph=4.8, ec=0.3),
        )
        self.assertEqual(res.status, 200)
        fert = res.json["recommendations"]["fertilizers"]
        self.assertGreater(fert["limeKg"], 0)
        self.assertEqual(fert["gypsumKg"], 0)
        actions_text = " ".join(res.json["recommendations"]["actions"]).lower()
        self.assertTrue("lime" in actions_text or "acid" in actions_text)

    def test_f4_3_saline_alkaline_soil_recommends_gypsum(self) -> None:
        for overrides in ({"ph": 8.8, "ec": 3.2}, {"ph": 7.8, "ec": 4.2}):
            res = self.server.client().post(
                "/api/soil/analyze",
                make_soil_payload(self.meta, **overrides),
            )
            self.assertEqual(res.status, 200)
            fert = res.json["recommendations"]["fertilizers"]
            self.assertGreater(fert["gypsumKg"], 0)
            self.assertEqual(fert["limeKg"], 0)
            actions_text = " ".join(res.json["recommendations"]["actions"]).lower()
            self.assertTrue("gypsum" in actions_text or "salin" in actions_text or "alkal" in actions_text)

    def test_f4_3_extreme_weather_triggers_advisory_actions(self) -> None:
        res = self.server.client().post(
            "/api/soil/analyze",
            make_soil_payload(self.meta, moisture=10, humidity=94, temperature=45),
        )
        self.assertEqual(res.status, 200)
        fert = res.json["recommendations"]["fertilizers"]
        for val in fert.values():
            if isinstance(val, (int, float)):
                self.assertTrue(math.isfinite(val))
                self.assertGreaterEqual(val, 0)
        actions_text = " ".join(res.json["recommendations"]["actions"]).lower()
        self.assertTrue(
            any(w in actions_text for w in ("irrigat", "moisture", "heat", "fung", "humid", "mulch"))
        )

    def test_f4_3_all_10_crops_finite_nonnegative_math(self) -> None:
        client = self.server.client()
        crops = self.meta["crops"]
        self.assertEqual(len(crops), 10)
        for crop_item in crops:
            crop_id = crop_item["id"] if isinstance(crop_item, dict) else str(crop_item)
            with self.subTest(crop=crop_id):
                res = client.post("/api/soil/analyze", make_soil_payload(self.meta, targetCrop=crop_id))
                self.assertEqual(res.status, 200)
                for val in res.json["recommendations"]["fertilizers"].values():
                    if isinstance(val, (int, float)):
                        self.assertTrue(math.isfinite(val))
                        self.assertGreaterEqual(val, 0)


class TestT2F4_4SoilDbIsolationBoundaries(unittest.TestCase):
    def test_f4_4_soil_record_write_isolated_from_bookings_and_forum(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            pre_b = _record_count(srv.data_dir, "bookings", ("bookings",))
            pre_f = _record_count(srv.data_dir, "forum", ("posts", "threads"))
            self.assertEqual(client.post("/api/soil/records", make_soil_payload(meta)).status, 201)
            self.assertEqual(client.post("/api/soil/records", make_soil_payload(meta)).status, 201)
            self.assertEqual(_record_count(srv.data_dir, "bookings", ("bookings",)), pre_b)
            self.assertEqual(_record_count(srv.data_dir, "forum", ("posts", "threads")), pre_f)

    def test_f4_4_analyze_only_does_not_persist(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            for _ in range(3):
                self.assertEqual(client.post("/api/soil/analyze", make_soil_payload(meta)).status, 200)
            self.assertEqual(_record_count(srv.data_dir, "soil_analytics", ("records",)), 0)

    def test_f4_4_unauthenticated_get_admin_soil_records_401(self) -> None:
        with EcoWingsServer() as srv:
            res = srv.client().get("/api/admin/soil-records")
            self.assertEqual(res.status, 401)
            self.assertEqual(res.json.get("error"), "Authentication required")

    def test_f4_4_farmer_and_expert_get_admin_soil_records_403(self) -> None:
        with EcoWingsServer() as srv:
            for role in ("farmer", "expert"):
                with self.subTest(role=role):
                    c = srv.client()
                    c.login_preset(role)
                    res = c.get("/api/admin/soil-records")
                    self.assertEqual(res.status, 403)
                    self.assertEqual(res.json.get("error"), "Admin/CRM access required")

    def test_f4_4_invalid_soil_record_payload_400_no_write(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            pre = _record_count(srv.data_dir, "soil_analytics", ("records",))
            for override in ({"area": -5}, {"targetCrop": "InvalidCrop"}):
                res = client.post("/api/soil/records", make_soil_payload(meta, **override))
                self.assertEqual(res.status, 400)
            self.assertEqual(_record_count(srv.data_dir, "soil_analytics", ("records",)), pre)


class TestT2F5_1AuthBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f5_1_wrong_password_returns_401(self) -> None:
        c = self.server.client()
        res = c.login(PRESETS["admin"]["email"], "WrongPassword")
        self.assertEqual(res.status, 401)
        self.assertIsNone(c.me().json["user"])

    def test_f5_1_unknown_email_returns_401(self) -> None:
        res = self.server.client().login("stranger@ecowings.in", "Admin@123")
        self.assertEqual(res.status, 401)

    def test_f5_1_empty_or_malformed_login_payload(self) -> None:
        c = self.server.client()
        for bad in ({}, "{bad"):
            res = c.post("/api/auth/login", bad)
            self.assertIn(res.status, (400, 401))

    def test_f5_1_forged_cookie_and_token_rejected(self) -> None:
        c = self.server.client(auth_mode="header")
        headers = {"Cookie": "ecowings_session=abc.def", "X-EcoWings-Token": "fake.token"}
        me = c.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status, 200)
        self.assertIsNone(me.json["user"])
        adm = c.get("/api/admin/bookings", headers=headers)
        self.assertEqual(adm.status, 401)

    def test_f5_1_role_switch_overwrites_admin_session(self) -> None:
        c = self.server.client(auth_mode="cookie")
        self.assertEqual(c.login_preset("admin").status, 200)
        self.assertEqual(c.login_preset("farmer").status, 200)
        self.assertEqual(c.me().json["user"]["role"], "farmer")
        self.assertEqual(c.get("/api/admin/bookings").status, 403)


class TestT2F5_2RbacBoundaries(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f5_2_unauthenticated_401_all_admin_routes(self) -> None:
        c = self.server.client()
        for method, path, body in (
            ("GET", "/api/admin/bookings", None),
            ("PATCH", "/api/admin/bookings/EW-BK-1", {"status": "Contacted"}),
            ("GET", "/api/admin/soil-records", None),
        ):
            res = c.request(method, path, body=body)
            self.assertEqual(res.status, 401)
            self.assertEqual(res.json.get("error"), "Authentication required")

    def test_f5_2_farmer_403_all_admin_routes(self) -> None:
        for mode in ("cookie", "header"):
            c = self.server.client(auth_mode=mode)
            c.login_preset("farmer")
            for method, path, body in (
                ("GET", "/api/admin/bookings", None),
                ("PATCH", "/api/admin/bookings/EW-BK-1", {"status": "Contacted"}),
                ("GET", "/api/admin/soil-records", None),
            ):
                res = c.request(method, path, body=body)
                self.assertEqual(res.status, 403)
                self.assertEqual(res.json.get("error"), "Admin/CRM access required")

    def test_f5_2_expert_403_all_admin_routes(self) -> None:
        c = self.server.client(auth_mode="cookie")
        c.login_preset("expert")
        for method, path, body in (
            ("GET", "/api/admin/bookings", None),
            ("PATCH", "/api/admin/bookings/EW-BK-1", {"status": "Contacted"}),
            ("GET", "/api/admin/soil-records", None),
        ):
            res = c.request(method, path, body=body)
            self.assertEqual(res.status, 403)
            self.assertEqual(res.json.get("error"), "Admin/CRM access required")

    def test_f5_2_mentor_403_all_admin_routes(self) -> None:
        c = self.server.client(auth_mode="cookie")
        c.login_preset("mentor")
        for method, path, body in (
            ("GET", "/api/admin/bookings", None),
            ("PATCH", "/api/admin/bookings/EW-BK-1", {"status": "Contacted"}),
            ("GET", "/api/admin/soil-records", None),
        ):
            res = c.request(method, path, body=body)
            self.assertEqual(res.status, 403)
            self.assertEqual(res.json.get("error"), "Admin/CRM access required")

    def test_f5_2_client_cannot_escalate_role_via_headers_or_body(self) -> None:
        c = self.server.client(auth_mode="cookie")
        c.login_preset("farmer")
        forged = {"X-Role": "admin", "X-User-Role": "admin"}
        self.assertEqual(c.get("/api/admin/bookings", headers=forged).status, 403)
        self.assertEqual(c.get("/api/admin/soil-records", headers=forged).status, 403)


if __name__ == "__main__":
    unittest.main()
