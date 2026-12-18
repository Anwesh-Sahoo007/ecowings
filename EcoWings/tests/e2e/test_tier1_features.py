"""Tier 1 E2E Feature Tests (85 happy-path tests across F1.1 - F5.2)."""

from __future__ import annotations

import json
import re
import unittest
import urllib.parse

from tests.e2e.harness import (
    BOOKING_STATUSES,
    CLEAN_ROUTES,
    EcoWingsServer,
    MockSensorServer,
    PRESETS,
    PROJECT_ROOT,
    extract_json_records,
    inspect_sqlite_db,
    make_booking_payload,
    make_soil_payload,
    parse_html,
    pick_crop_id,
    pick_soil_type_id,
    read_json_mirror,
    read_json_mirror_raw,
)


def _resolve_asset_url(href: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("/"):
        return href
    return "/" + href.lstrip("./")


def _fetch_all_stylesheets(client) -> tuple[list[str], str]:
    css_urls: list[str] = []
    seen: set[str] = set()
    for route in CLEAN_ROUTES:
        resp = client.get(route)
        if resp.status == 200:
            parsed = parse_html(resp.text)
            for href in parsed.stylesheets:
                resolved = _resolve_asset_url(href)
                if resolved not in seen:
                    seen.add(resolved)
                    css_urls.append(resolved)
    chunks: list[str] = []
    for url in css_urls:
        css_resp = client.get(url)
        if css_resp.status == 200:
            chunks.append(css_resp.text)
    return css_urls, "\n".join(chunks)


def _fetch_page_and_scripts(client, route: str) -> tuple[str, str]:
    resp = client.get(route)
    if resp.status != 200:
        return "", ""
    parsed = parse_html(resp.text)
    js_chunks: list[str] = []
    for src in parsed.scripts:
        js_resp = client.get(_resolve_asset_url(src))
        if js_resp.status == 200:
            js_chunks.append(js_resp.text)
    return resp.text, "\n".join(js_chunks)


class TestF1_1VisualDesignSystem(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f1_1_html_routes_utf8_and_viewport(self) -> None:
        client = self.server.client()
        for route in CLEAN_ROUTES:
            with self.subTest(route=route):
                resp = client.get(route)
                self.assertEqual(resp.status, 200)
                ctype = resp.header("Content-Type").lower()
                self.assertIn("text/html", ctype)
                self.assertIn("utf-8", ctype)
                parsed = parse_html(resp.text)
                self.assertEqual(parsed.meta_charset, "utf-8")
                self.assertTrue(parsed.has_viewport_meta)
                self.assertGreater(len(parsed.stylesheets), 0)

    def test_f1_1_discovered_stylesheets_serve_200(self) -> None:
        client = self.server.client()
        seen: set[str] = set()
        for route in CLEAN_ROUTES:
            resp = client.get(route)
            self.assertEqual(resp.status, 200)
            for href in parse_html(resp.text).stylesheets:
                url = _resolve_asset_url(href)
                if url in seen:
                    continue
                seen.add(url)
                css_resp = client.get(url)
                self.assertEqual(css_resp.status, 200, f"Stylesheet {url} failed")
                self.assertIn("text/css", css_resp.header("Content-Type").lower())
                self.assertGreater(len(css_resp.text.strip()), 0)
        self.assertGreater(len(seen), 0)

    def test_f1_1_white_primary_and_green_secondary_palette(self) -> None:
        client = self.server.client()
        css_urls, css_text = _fetch_all_stylesheets(client)
        self.assertGreater(len(css_urls), 0)
        lower_css = css_text.lower()
        has_white = any(tok in lower_css for tok in ("#ffffff", "#fff", "#f6faf7", "rgb(255, 255, 255)"))
        has_green = any(tok in lower_css for tok in ("#14532d", "#1b7a43", "#22c55e"))
        self.assertTrue(has_white, "Expected white primary palette tokens in CSS")
        self.assertTrue(has_green, "Expected green secondary palette tokens in CSS")

    def test_f1_1_semitransparent_ribbons_and_responsive_media(self) -> None:
        client = self.server.client()
        _, css_text = _fetch_all_stylesheets(client)
        rgba_matches = re.findall(
            r"rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*(0?\.\d+|0|1(?:\.0+)?)\s*\)",
            css_text,
            flags=re.IGNORECASE,
        )
        semi_transparent = [float(a) for a in rgba_matches if 0.0 < float(a) < 1.0]
        self.assertGreater(len(semi_transparent), 0, "Expected semi-transparent rgba() ribbon styles")
        self.assertIn("@media", css_text.lower())

    def test_f1_1_shared_nav_and_discovered_scripts_serve_200(self) -> None:
        client = self.server.client()
        expected_targets = ("/", "/forum", "/booking", "/soil-dashboard")
        for route in CLEAN_ROUTES:
            with self.subTest(route=route):
                resp = client.get(route)
                self.assertEqual(resp.status, 200)
                parsed = parse_html(resp.text)
                for src in parsed.scripts:
                    js_resp = client.get(_resolve_asset_url(src))
                    self.assertEqual(js_resp.status, 200)
                    self.assertIn("javascript", js_resp.header("Content-Type").lower())
                norm_links = {
                    _resolve_asset_url(link).split("?")[0].replace(".html", "").replace("/index", "/")
                    for link in parsed.links
                }
                for target in expected_targets:
                    self.assertIn(target, norm_links, f"Missing nav link {target} on {route}")


class TestF1_2LandingPage(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def _landing_text(self) -> tuple[str, str]:
        resp = self.server.client().get("/")
        self.assertEqual(resp.status, 200)
        return resp.text, parse_html(resp.text).visible_text.lower()

    def test_f1_2_landing_vision_and_mission_sections(self) -> None:
        _, text = self._landing_text()
        self.assertIn("ecowings", text)
        self.assertIn("vision", text)
        self.assertIn("mission", text)
        self.assertGreater(len(text), 400)

    def test_f1_2_landing_what_and_who_it_helps(self) -> None:
        _, text = self._landing_text()
        self.assertIn("farmer", text)
        self.assertTrue("expert" in text or "mentor" in text)
        self.assertTrue("admin" in text or "crm" in text)

    def test_f1_2_landing_indian_agri_problems_solved(self) -> None:
        _, text = self._landing_text()
        self.assertTrue("fertilizer" in text or "soil degradation" in text)
        self.assertTrue("peer" in text or "coordination" in text or "community" in text)
        self.assertTrue("spray" in text or "labour" in text or "labor" in text or "manual" in text)

    def test_f1_2_landing_services_and_solutions_presented(self) -> None:
        _, text = self._landing_text()
        self.assertIn("forum", text)
        self.assertIn("soil", text)
        self.assertTrue("drone" in text or "machinery" in text or "spraying" in text)

    def test_f1_2_landing_why_join_and_ctas(self) -> None:
        raw_html, text = self._landing_text()
        self.assertTrue("join" in text or "movement" in text)
        parsed = parse_html(raw_html)
        links = {_resolve_asset_url(l).split("?")[0].replace(".html", "") for l in parsed.links}
        self.assertIn("/forum", links)
        self.assertIn("/booking", links)
        self.assertIn("/soil-dashboard", links)


class TestF1_3VisionMissionDoc(unittest.TestCase):
    DOC_PATH = PROJECT_ROOT / "VISION_AND_MISSION.md"

    def test_f1_3_vision_mission_md_exists_at_root(self) -> None:
        self.assertTrue(self.DOC_PATH.is_file(), f"Missing {self.DOC_PATH}")
        self.assertGreater(self.DOC_PATH.stat().st_size, 500)

    def test_f1_3_vision_mission_exec_summary_headings(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("vision", text)
        self.assertIn("mission", text)
        self.assertIn("executive summary", text)

    def test_f1_3_documents_indian_agri_problems(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertTrue("fertilizer" in text or "soil degradation" in text)
        self.assertTrue("peer" in text or "coordination" in text)
        self.assertTrue("spray" in text or "labour" in text or "labor" in text)

    def test_f1_3_documents_solutions_and_stakeholders(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("forum", text)
        self.assertIn("soil", text)
        self.assertTrue("drone" in text or "machinery" in text)
        self.assertIn("farmer", text)
        self.assertTrue("expert" in text or "mentor" in text)
        self.assertTrue("admin" in text or "crm" in text)

    def test_f1_3_valid_utf8_markdown_syntax(self) -> None:
        raw = self.DOC_PATH.read_bytes()
        text = raw.decode("utf-8", errors="strict")
        self.assertNotIn("\ufffd", text)
        self.assertRegex(text, r"(?m)^#{1,6}\s+\S+")


class TestF1_4TechnologiesDoc(unittest.TestCase):
    DOC_PATH = PROJECT_ROOT / "TECHNOLOGIES.md"

    def test_f1_4_technologies_md_exists_at_root(self) -> None:
        self.assertTrue(self.DOC_PATH.is_file(), f"Missing {self.DOC_PATH}")
        self.assertGreater(self.DOC_PATH.stat().st_size, 500)

    def test_f1_4_documents_python_stdlib_backend(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("python", text)
        self.assertTrue("http.server" in text or "threadinghttpserver" in text)
        self.assertIn("sqlite3", text)
        self.assertIn("json", text)
        self.assertTrue("hmac" in text or "hashlib" in text)

    def test_f1_4_documents_vanilla_frontend_stack(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("html", text)
        self.assertIn("css", text)
        self.assertIn("javascript", text)

    def test_f1_4_documents_three_isolated_dbs_and_json(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8").lower()
        self.assertIn("bookings", text)
        self.assertIn("soil_analytics", text)
        self.assertIn("forum", text)
        self.assertIn(".json", text)

    def test_f1_4_documents_startup_and_env_vars(self) -> None:
        text = self.DOC_PATH.read_text(encoding="utf-8")
        self.assertIn("app.py", text)
        self.assertIn("ECOWINGS_PORT", text)
        self.assertIn("ECOWINGS_DATA_DIR", text)
        self.assertIn("ECOWINGS_SENSOR_URL", text)


class TestF2_1ForumChannels(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_1_channels_returns_exact_37_channels(self) -> None:
        resp = self.server.client().get("/api/forum/channels")
        self.assertEqual(resp.status, 200)
        self.assertEqual(len(resp.json["channels"]), 37)

    def test_f2_1_pan_india_national_channel_metadata(self) -> None:
        resp = self.server.client().get("/api/forum/channels")
        self.assertEqual(resp.status, 200)
        channels = {c["id"]: c for c in resp.json["channels"]}
        self.assertIn("pan-india", channels)
        pan = channels["pan-india"]
        self.assertEqual(pan["name"], "Pan-India")
        self.assertEqual(pan["type"], "national")
        self.assertIsInstance(pan["postCount"], int)
        self.assertGreaterEqual(pan["postCount"], 0)

    def test_f2_1_major_agricultural_states_present(self) -> None:
        resp = self.server.client().get("/api/forum/channels")
        names = {c["name"].lower() for c in resp.json["channels"]}
        expected = (
            "uttar pradesh",
            "punjab",
            "maharashtra",
            "gujarat",
            "tamil nadu",
            "rajasthan",
            "bihar",
            "karnataka",
            "west bengal",
            "madhya pradesh",
        )
        for state in expected:
            self.assertIn(state, names)

    def test_f2_1_union_territories_and_type_counts(self) -> None:
        resp = self.server.client().get("/api/forum/channels")
        channels = resp.json["channels"]
        nationals = [c for c in channels if c.get("type") == "national"]
        sub_national = [c for c in channels if c.get("type") != "national"]
        self.assertEqual(len(nationals), 1)
        self.assertEqual(len(sub_national), 36)
        names = {c["name"].lower() for c in channels}
        for ut in ("delhi", "ladakh", "puducherry", "chandigarh"):
            self.assertTrue(any(ut in n for n in names), f"Missing UT {ut}")

    def test_f2_1_channel_post_count_increments(self) -> None:
        client = self.server.client()
        before_channels = {c["id"]: c["postCount"] for c in client.get("/api/forum/channels").json["channels"]}
        before_count = before_channels["punjab"]
        post_resp = client.post(
            "/api/forum/posts",
            {
                "channelId": "punjab",
                "title": "Post count increment probe",
                "body": "Checking Punjab postCount delta.",
                "language": "en",
                "cropTag": "Wheat",
            },
        )
        self.assertEqual(post_resp.status, 201)
        after_channels = {c["id"]: c["postCount"] for c in client.get("/api/forum/channels").json["channels"]}
        self.assertEqual(after_channels["punjab"], before_count + 1)


class TestF2_2BilingualPostsAndReplies(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_2_create_english_post_and_fetch(self) -> None:
        client = self.server.client()
        payload = {
            "channelId": "punjab",
            "title": "Yellow rust management",
            "body": "Apply propiconazole only after scouting.",
            "language": "en",
            "cropTag": "Wheat",
        }
        res = client.post("/api/forum/posts", payload)
        self.assertEqual(res.status, 201)
        post = res.json["post"]
        self.assertEqual(post["title"], payload["title"])
        fetched = client.get("/api/forum/posts?channel=punjab").json["posts"]
        match = [p for p in fetched if p["id"] == post["id"]]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["body"], payload["body"])
        self.assertEqual(match[0]["language"], "en")
        self.assertEqual(match[0]["cropTag"], "Wheat")

    def test_f2_2_create_hindi_devanagari_post_roundtrip(self) -> None:
        client = self.server.client()
        payload = {
            "channelId": "uttar-pradesh",
            "title": "गेहूँ की फसल में पीलापन",
            "body": "गेहूँ की फसल में पीलापन और यूरिया की सही मात्रा क्या हो?",
            "language": "hi",
            "cropTag": "Wheat",
        }
        res = client.post("/api/forum/posts", payload)
        self.assertEqual(res.status, 201)
        post = res.json["post"]
        self.assertEqual(post["title"], payload["title"])
        self.assertEqual(post["body"], payload["body"])
        fetched = client.get("/api/forum/posts?channel=uttar-pradesh").json["posts"]
        match = [p for p in fetched if p["id"] == post["id"]]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["title"], payload["title"])
        self.assertEqual(match[0]["body"], payload["body"])

    def test_f2_2_create_mixed_hindi_english_post(self) -> None:
        client = self.server.client()
        payload = {
            "channelId": "bihar",
            "title": "DAP + यूरिया schedule for धान (Paddy)",
            "body": "45kg bag urea aur 20kg MOP split dose कब डालें?",
            "language": "hi",
            "cropTag": "Rice",
        }
        res = client.post("/api/forum/posts", payload)
        self.assertEqual(res.status, 201)
        post = res.json["post"]
        fetched = client.get("/api/forum/posts?channel=bihar").json["posts"]
        match = [p for p in fetched if p["id"] == post["id"]]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0]["title"], payload["title"])
        self.assertEqual(match[0]["body"], payload["body"])

    def test_f2_2_reply_in_hindi_to_post(self) -> None:
        client = self.server.client()
        post_res = client.post(
            "/api/forum/posts",
            {
                "channelId": "pan-india",
                "title": "Need nitrogen timing advice",
                "body": "When should top dressing be done?",
                "language": "en",
                "cropTag": "Wheat",
            },
        )
        self.assertEqual(post_res.status, 201)
        post_id = post_res.json["post"]["id"]
        reply_body = "मिट्टी की जांच के बाद ही यूरिया डालें।"
        reply_res = client.post(
            f"/api/forum/posts/{post_id}/replies",
            {"body": reply_body, "language": "hi"},
        )
        self.assertEqual(reply_res.status, 201)
        self.assertEqual(reply_res.json["reply"]["body"], reply_body)
        posts = client.get("/api/forum/posts?channel=pan-india").json["posts"]
        parent = next(p for p in posts if p["id"] == post_id)
        self.assertTrue(any(r["body"] == reply_body for r in parent["replies"]))

    def test_f2_2_reply_in_english_as_expert_to_hindi_post(self) -> None:
        client = self.server.client()
        self.assertEqual(client.login_preset("expert").status, 200)
        post_res = client.post(
            "/api/forum/posts",
            {
                "channelId": "gujarat",
                "title": "कपास में सफेद मक्खी नियंत्रण",
                "body": "स्प्रे कब करें?",
                "language": "hi",
                "cropTag": "Cotton",
            },
        )
        self.assertEqual(post_res.status, 201)
        post_id = post_res.json["post"]["id"]
        reply_body = "Scout 5 plants per acre and use neem oil before chemical spray."
        reply_res = client.post(
            f"/api/forum/posts/{post_id}/replies",
            {"body": reply_body, "language": "en"},
        )
        self.assertEqual(reply_res.status, 201)
        reply = reply_res.json["reply"]
        self.assertEqual(reply["body"], reply_body)
        self.assertEqual(reply["authorRole"], "expert")
        self.assertEqual(reply["authorName"], PRESETS["expert"]["name"])


class TestF2_3PreSeededThreads(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_3_pan_india_preseeded_on_fresh_startup(self) -> None:
        resp = self.server.client().get("/api/forum/posts?channel=pan-india")
        self.assertEqual(resp.status, 200)
        self.assertGreaterEqual(len(resp.json["posts"]), 1)

    def test_f2_3_preseeded_includes_english_and_hindi(self) -> None:
        client = self.server.client()
        channels = client.get("/api/forum/channels").json["channels"]
        all_posts: list[dict] = []
        for ch in channels:
            if ch["postCount"] > 0:
                posts = client.get(f"/api/forum/posts?channel={ch['id']}").json["posts"]
                all_posts.extend(posts)
        self.assertGreater(len(all_posts), 0)
        has_hindi = any(
            re.search(r"[\u0900-\u097F]", f"{p.get('title', '')} {p.get('body', '')}")
            for p in all_posts
        )
        has_english = any(
            re.search(r"[A-Za-z]{4,}", f"{p.get('title', '')} {p.get('body', '')}")
            for p in all_posts
        )
        self.assertTrue(has_hindi, "Expected at least one pre-seeded Hindi thread")
        self.assertTrue(has_english, "Expected at least one pre-seeded English thread")

    def test_f2_3_key_state_channels_preseeded(self) -> None:
        channels = self.server.client().get("/api/forum/channels").json["channels"]
        non_national_seeded = [c for c in channels if c["id"] != "pan-india" and c["postCount"] >= 1]
        self.assertGreaterEqual(len(non_national_seeded), 2)

    def test_f2_3_preseeded_threads_have_replies_and_metadata(self) -> None:
        client = self.server.client()
        channels = client.get("/api/forum/channels").json["channels"]
        all_posts: list[dict] = []
        for ch in channels:
            if ch["postCount"] > 0:
                all_posts.extend(client.get(f"/api/forum/posts?channel={ch['id']}").json["posts"])
        self.assertGreater(len(all_posts), 0)
        for post in all_posts:
            for key in ("id", "title", "body", "authorName", "authorRole"):
                self.assertIn(key, post)
        self.assertTrue(any(len(p.get("replies", [])) >= 1 for p in all_posts))

    def test_f2_3_seeding_idempotent_across_restart(self) -> None:
        with EcoWingsServer() as srv:
            before = {
                c["id"]: c["postCount"]
                for c in srv.client().get("/api/forum/channels").json["channels"]
            }
            srv.restart()
            after = {
                c["id"]: c["postCount"]
                for c in srv.client().get("/api/forum/channels").json["channels"]
            }
            self.assertEqual(before, after)


class TestF2_4ForumPersistenceAndSearch(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f2_4_forum_sqlite_and_json_mirror_updated(self) -> None:
        client = self.server.client()
        marker = "मक्का उर्वरक जांच टोकन 901"
        res = client.post(
            "/api/forum/posts",
            {
                "channelId": "madhya-pradesh",
                "title": marker,
                "body": "क्या मक्का में जिंक सल्फेट डालना चाहिए?",
                "language": "hi",
                "cropTag": "Maize",
            },
        )
        self.assertEqual(res.status, 201)
        db_dump = json.dumps(inspect_sqlite_db(self.server.data_dir, "forum")["tables"], ensure_ascii=False)
        self.assertIn(marker, db_dump)
        raw_json = read_json_mirror_raw(self.server.data_dir, "forum")
        self.assertIn(marker, raw_json)
        read_json_mirror(self.server.data_dir, "forum")

    def test_f2_4_forum_persists_across_server_restart(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            title = "RestartPersistThread-2026"
            reply_txt = "पुनरारंभ के बाद भी उत्तर सुरक्षित है।"
            p_res = client.post(
                "/api/forum/posts",
                {
                    "channelId": "pan-india",
                    "title": title,
                    "body": "Testing persistence across restart.",
                    "language": "en",
                    "cropTag": "Wheat",
                },
            )
            self.assertEqual(p_res.status, 201)
            post_id = p_res.json["post"]["id"]
            r_res = client.post(
                f"/api/forum/posts/{post_id}/replies",
                {"body": reply_txt, "language": "hi"},
            )
            self.assertEqual(r_res.status, 201)

            srv.restart()
            posts = srv.client().get("/api/forum/posts?channel=pan-india").json["posts"]
            match = next((p for p in posts if p["id"] == post_id), None)
            self.assertIsNotNone(match)
            self.assertEqual(match["title"], title)
            self.assertTrue(any(r["body"] == reply_txt for r in match["replies"]))

    def test_f2_4_search_english_keyword(self) -> None:
        client = self.server.client()
        client.post(
            "/api/forum/posts",
            {
                "channelId": "pan-india",
                "title": "AlphaBlightToken scouting",
                "body": "Check lower leaves first.",
                "language": "en",
                "cropTag": "Potato",
            },
        )
        client.post(
            "/api/forum/posts",
            {
                "channelId": "pan-india",
                "title": "BetaIrrigationToken scheduling",
                "body": "Use drip moisture sensor.",
                "language": "en",
                "cropTag": "Cotton",
            },
        )
        res = client.get("/api/forum/posts?channel=pan-india&q=AlphaBlightToken")
        self.assertEqual(res.status, 200)
        titles = [p["title"] for p in res.json["posts"]]
        self.assertTrue(any("AlphaBlightToken" in t for t in titles))
        self.assertFalse(any("BetaIrrigationToken" in t for t in titles))

    def test_f2_4_search_hindi_keyword(self) -> None:
        client = self.server.client()
        kw = "जिंकसल्फेटपरीक्षण"
        client.post(
            "/api/forum/posts",
            {
                "channelId": "uttar-pradesh",
                "title": f"धान में {kw} रिपोर्ट",
                "body": "खैरा रोग से बचाव।",
                "language": "hi",
                "cropTag": "Rice",
            },
        )
        encoded = urllib.parse.quote(kw)
        res = client.get(f"/api/forum/posts?channel=uttar-pradesh&q={encoded}")
        self.assertEqual(res.status, 200)
        self.assertTrue(any(kw in p["title"] for p in res.json["posts"]))

    def test_f2_4_filter_by_author_role(self) -> None:
        farmer_client = self.server.client()
        farmer_client.login_preset("farmer")
        farmer_client.post(
            "/api/forum/posts",
            {
                "channelId": "pan-india",
                "title": "FarmerRoleFilterProbe",
                "body": "Farmer question",
                "language": "en",
                "cropTag": "Wheat",
            },
        )
        expert_client = self.server.client()
        expert_client.login_preset("expert")
        exp_res = expert_client.post(
            "/api/forum/posts",
            {
                "channelId": "pan-india",
                "title": "ExpertRoleFilterProbe",
                "body": "Expert advisory",
                "language": "en",
                "cropTag": "Wheat",
            },
        )
        self.assertEqual(exp_res.status, 201)
        res = self.server.client().get("/api/forum/posts?channel=pan-india&role=expert")
        self.assertEqual(res.status, 200)
        posts = res.json["posts"]
        self.assertGreater(len(posts), 0)
        self.assertTrue(all(p["authorRole"] == "expert" for p in posts))
        self.assertTrue(any(p["title"] == "ExpertRoleFilterProbe" for p in posts))


class TestF3_1ServiceBookingForm(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f3_1_create_soil_testing_booking(self) -> None:
        payload = make_booking_payload(serviceType="soil_testing")
        res = self.server.client().post("/api/bookings", payload)
        self.assertEqual(res.status, 201)
        self.assertTrue(str(res.json["bookingId"]).startswith("EW-BK-"))
        self.assertEqual(res.json["status"], "Pending")
        self.assertEqual(res.json["booking"]["fullName"], payload["fullName"])
        self.assertEqual(res.json["booking"]["serviceType"], "soil_testing")

    def test_f3_1_create_drone_spraying_booking_all_optional(self) -> None:
        payload = make_booking_payload(
            serviceType="drone_spraying",
            email="harpreet@example.in",
            coordinates="30.78,75.47",
            notes="Morning slot",
        )
        res = self.server.client().post("/api/bookings", payload)
        self.assertEqual(res.status, 201)
        booking = res.json["booking"]
        self.assertEqual(booking["serviceType"], "drone_spraying")
        self.assertEqual(booking["email"], "harpreet@example.in")
        self.assertEqual(booking["coordinates"], "30.78,75.47")
        self.assertEqual(booking["notes"], "Morning slot")

    def test_f3_1_create_machinery_spraying_booking(self) -> None:
        payload = make_booking_payload(
            phone="6123456789",
            pincode="411001",
            serviceType="machinery_spraying",
            landAreaAcres=12.0,
        )
        res = self.server.client().post("/api/bookings", payload)
        self.assertEqual(res.status, 201)
        self.assertTrue(str(res.json["bookingId"]).startswith("EW-BK-"))
        self.assertEqual(res.json["status"], "Pending")

    def test_f3_1_create_combo_booking_without_optional_fields(self) -> None:
        payload = make_booking_payload(serviceType="combo_soil_and_spray")
        payload.pop("email", None)
        payload.pop("coordinates", None)
        payload.pop("notes", None)
        res = self.server.client().post("/api/bookings", payload)
        self.assertEqual(res.status, 201)
        self.assertTrue(str(res.json["bookingId"]).startswith("EW-BK-"))
        self.assertEqual(res.json["status"], "Pending")

    def test_f3_1_booking_page_renders_service_options(self) -> None:
        html_text, js_text = _fetch_page_and_scripts(self.server.client(), "/booking")
        combined = f"{html_text}\n{js_text}".lower()
        self.assertIn("soil_testing", combined)
        self.assertIn("drone_spraying", combined)
        self.assertIn("machinery_spraying", combined)
        self.assertIn("combo_soil_and_spray", combined)


class TestF3_2BookingDatabase(unittest.TestCase):
    def test_f3_2_booking_creates_db_and_json_files(self) -> None:
        with EcoWingsServer() as srv:
            res = srv.client().post("/api/bookings", make_booking_payload())
            self.assertEqual(res.status, 201)
            db_path = srv.data_dir / "bookings.db"
            json_path = srv.data_dir / "bookings.json"
            self.assertTrue(db_path.is_file())
            self.assertTrue(json_path.is_file())
            self.assertGreater(db_path.stat().st_size, 0)
            self.assertGreater(json_path.stat().st_size, 0)

    def test_f3_2_booking_persisted_in_sqlite(self) -> None:
        with EcoWingsServer() as srv:
            res = srv.client().post("/api/bookings", make_booking_payload())
            self.assertEqual(res.status, 201)
            bid = res.json["bookingId"]
            info = inspect_sqlite_db(srv.data_dir, "bookings")
            dump = json.dumps(info["tables"], ensure_ascii=False)
            self.assertIn(bid, dump)
            self.assertIn("9876543210", dump)
            self.assertIn("142026", dump)
            self.assertIn("soil_testing", dump)
            self.assertIn("Pending", dump)

    def test_f3_2_booking_json_mirror_pretty_utf8(self) -> None:
        with EcoWingsServer() as srv:
            res = srv.client().post("/api/bookings", make_booking_payload())
            self.assertEqual(res.status, 201)
            bid = res.json["bookingId"]
            raw = read_json_mirror_raw(srv.data_dir, "bookings")
            self.assertIn("\n  ", raw)
            self.assertIn(bid, raw)
            parsed = json.loads(raw)
            records = extract_json_records(parsed, ("bookings",))
            self.assertTrue(any(bid in json.dumps(r, ensure_ascii=False) for r in records))

    def test_f3_2_booking_persists_across_restart(self) -> None:
        with EcoWingsServer() as srv:
            res = srv.client().post("/api/bookings", make_booking_payload())
            self.assertEqual(res.status, 201)
            bid = res.json["bookingId"]
            srv.restart()
            admin = srv.client()
            self.assertEqual(admin.login_preset("admin").status, 200)
            list_res = admin.get("/api/admin/bookings")
            self.assertEqual(list_res.status, 200)
            ids = [b.get("bookingId") or b.get("id") for b in list_res.json["bookings"]]
            self.assertIn(bid, ids)

    def test_f3_2_booking_hindi_village_notes_utf8(self) -> None:
        with EcoWingsServer() as srv:
            village = "रामपुर"
            notes = "सुबह छिड़काव करें"
            res = srv.client().post(
                "/api/bookings",
                make_booking_payload(village=village, notes=notes),
            )
            self.assertEqual(res.status, 201)
            raw_json = read_json_mirror_raw(srv.data_dir, "bookings")
            self.assertIn(village, raw_json)
            self.assertIn(notes, raw_json)
            db_dump = json.dumps(inspect_sqlite_db(srv.data_dir, "bookings")["tables"], ensure_ascii=False)
            self.assertIn(village, db_dump)
            self.assertIn(notes, db_dump)


class TestF3_3AdminCrmWorkflow(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f3_3_admin_lists_bookings_and_counts(self) -> None:
        pub = self.server.client()
        b1 = pub.post("/api/bookings", make_booking_payload(fullName="Farmer One")).json["bookingId"]
        b2 = pub.post("/api/bookings", make_booking_payload(fullName="Farmer Two")).json["bookingId"]
        admin = self.server.client()
        self.assertEqual(admin.login_preset("admin").status, 200)
        res = admin.get("/api/admin/bookings")
        self.assertEqual(res.status, 200)
        bookings = res.json["bookings"]
        self.assertGreaterEqual(len(bookings), 2)
        ids = {b.get("bookingId") or b.get("id") for b in bookings}
        self.assertIn(b1, ids)
        self.assertIn(b2, ids)
        self.assertIsInstance(res.json.get("counts"), dict)

    def test_f3_3_admin_transitions_pending_contacted_confirmed(self) -> None:
        bid = self.server.client().post("/api/bookings", make_booking_payload()).json["bookingId"]
        admin = self.server.client()
        self.assertEqual(admin.login_preset("admin").status, 200)
        r1 = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Contacted"})
        self.assertEqual(r1.status, 200)
        self.assertEqual(r1.json["booking"]["status"], "Contacted")
        r2 = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Confirmed"})
        self.assertEqual(r2.status, 200)
        self.assertEqual(r2.json["booking"]["status"], "Confirmed")

    def test_f3_3_admin_transitions_scheduled_completed(self) -> None:
        bid = self.server.client().post("/api/bookings", make_booking_payload()).json["bookingId"]
        admin = self.server.client()
        admin.login_preset("admin")
        admin.patch(f"/api/admin/bookings/{bid}", {"status": "Confirmed"})
        r1 = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Scheduled"})
        self.assertEqual(r1.status, 200)
        self.assertEqual(r1.json["booking"]["status"], "Scheduled")
        r2 = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Completed"})
        self.assertEqual(r2.status, 200)
        self.assertEqual(r2.json["booking"]["status"], "Completed")

    def test_f3_3_admin_cancelled_and_crm_notes_persisted(self) -> None:
        bid = self.server.client().post("/api/bookings", make_booking_payload()).json["bookingId"]
        admin = self.server.client()
        admin.login_preset("admin")
        note = "किसान ने अगली तारीख मांगी"
        res = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Cancelled", "crmNotes": note})
        self.assertEqual(res.status, 200)
        self.assertEqual(res.json["booking"]["status"], "Cancelled")
        self.assertEqual(res.json["booking"]["crmNotes"], note)
        raw = read_json_mirror_raw(self.server.data_dir, "bookings")
        self.assertIn(note, raw)
        self.assertIn("Cancelled", raw)

    def test_f3_3_booking_page_has_crm_workflow_statuses(self) -> None:
        html_text, js_text = _fetch_page_and_scripts(self.server.client(), "/booking")
        combined = f"{html_text}\n{js_text}"
        for status in BOOKING_STATUSES:
            self.assertIn(status, combined)


class TestF4_1SoilCol1SensorAndManual(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f4_1_metadata_returns_6_soil_types_and_10_crops(self) -> None:
        res = self.server.client().get("/api/soil/metadata")
        self.assertEqual(res.status, 200)
        self.assertEqual(len(res.json["soilTypes"]), 6)
        self.assertEqual(len(res.json["crops"]), 10)
        self.assertIn("safeLimits", res.json)

    def test_f4_1_sensor_reading_simulated_when_unset(self) -> None:
        res = self.server.client().get("/api/soil/sensor-reading")
        self.assertEqual(res.status, 200)
        self.assertEqual(res.json["source"], "simulated")
        self.assertFalse(res.json["remoteConfigured"])
        reading = res.json["reading"]
        for key in (
            "nitrogen",
            "phosphorus",
            "potassium",
            "ph",
            "ec",
            "moisture",
            "humidity",
            "temperature",
            "soilType",
            "capturedAt",
        ):
            self.assertIn(key, reading)

    def test_f4_1_sensor_reading_with_preset_param(self) -> None:
        client = self.server.client()
        meta = client.get("/api/soil/metadata").json
        preset_id = pick_soil_type_id(meta)
        res = client.get(f"/api/soil/sensor-reading?preset={urllib.parse.quote(preset_id)}")
        self.assertEqual(res.status, 200)
        reading = res.json["reading"]
        for key in ("nitrogen", "phosphorus", "potassium", "ph", "ec", "moisture", "humidity", "temperature"):
            self.assertIsInstance(reading[key], (int, float))

    def test_f4_1_sensor_reading_uses_live_remote_url(self) -> None:
        remote_payload = {
            "nitrogen": 311,
            "phosphorus": 24,
            "potassium": 244,
            "ph": 6.9,
            "ec": 0.51,
            "moisture": 58,
            "humidity": 63,
            "temperature": 28.2,
            "soilType": "Alluvial",
            "capturedAt": "2026-12-12T12:30:00Z",
        }
        with MockSensorServer(payload=remote_payload) as mock:
            with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": mock.url}) as srv:
                res = srv.client().get("/api/soil/sensor-reading")
                self.assertEqual(res.status, 200)
                self.assertTrue(res.json["remoteConfigured"])
                self.assertNotEqual(res.json["source"], "simulated")
                self.assertEqual(res.json["reading"]["nitrogen"], 311)
                self.assertEqual(res.json["reading"]["potassium"], 244)

    def test_f4_1_manual_analyze_accepts_full_payload(self) -> None:
        client = self.server.client()
        meta = client.get("/api/soil/metadata").json
        payload = make_soil_payload(meta, area=2.5, areaUnit="acres")
        res = client.post("/api/soil/analyze", payload)
        self.assertEqual(res.status, 200)
        self.assertIn("inputs", res.json)
        self.assertIn("safeLimitsComparison", res.json)
        self.assertIn("recommendations", res.json)


class TestF4_2SoilCol2SafeLimits(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()
        cls.meta = cls.server.client().get("/api/soil/metadata").json

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f4_2_metadata_exposes_icar_and_prototype_limits(self) -> None:
        limits_str = json.dumps(self.meta["safeLimits"], ensure_ascii=False).lower()
        for param in ("nitrogen", "phosphorus", "potassium", "ph", "ec", "moisture", "humidity", "temperature"):
            if param == "ph":
                found = bool(re.search(r"\bph\b", limits_str))
            elif param == "ec":
                found = bool(re.search(r"\bec\b", limits_str)) or "electrical" in limits_str
            else:
                found = param in limits_str
            self.assertTrue(
                found,
                f"Missing safe limit metadata for {param}",
            )
        self.assertIn("icar", limits_str)
        self.assertTrue("prototype" in limits_str or "threshold" in limits_str)

    def test_f4_2_analyze_returns_8_safe_limit_comparisons(self) -> None:
        res = self.server.client().post("/api/soil/analyze", make_soil_payload(self.meta))
        self.assertEqual(res.status, 200)
        comp = res.json["safeLimitsComparison"]
        self.assertEqual(len(comp), 8)
        for item in comp:
            self.assertIn("status", item)
            self.assertIn("label", item)
            self.assertIn("source", item)

    def test_f4_2_optimal_inputs_marked_optimal(self) -> None:
        payload = make_soil_payload(
            self.meta,
            nitrogen=320,
            phosphorus=20,
            potassium=200,
            ph=6.8,
            ec=0.4,
            moisture=55,
            humidity=60,
            temperature=26,
        )
        res = self.server.client().post("/api/soil/analyze", payload)
        self.assertEqual(res.status, 200)
        for item in res.json["safeLimitsComparison"]:
            st = str(item["status"]).lower()
            self.assertTrue("optimal" in st or "safe" in st or "normal" in st, f"Unexpected status {item}")

    def test_f4_2_low_npk_and_acidic_ph_flagged(self) -> None:
        payload = make_soil_payload(self.meta, nitrogen=90, phosphorus=6, potassium=60, ph=4.8)
        res = self.server.client().post("/api/soil/analyze", payload)
        self.assertEqual(res.status, 200)
        by_key = {json.dumps(item).lower(): str(item["status"]).lower() for item in res.json["safeLimitsComparison"]}
        joined = json.dumps(res.json["safeLimitsComparison"], ensure_ascii=False).lower()
        self.assertIn("low", joined)
        self.assertTrue("acidic" in joined or "low" in joined)
        for param in ("nitrogen", "phosphorus", "potassium"):
            matches = [st for k, st in by_key.items() if param in k or f'"{param[0]}"' in k]
            self.assertTrue(any("low" in st or "deficient" in st for st in matches), f"{param} not flagged Low")

    def test_f4_2_high_npk_alkaline_saline_flagged(self) -> None:
        payload = make_soil_payload(
            self.meta,
            nitrogen=700,
            phosphorus=80,
            potassium=450,
            ph=8.8,
            ec=3.2,
        )
        res = self.server.client().post("/api/soil/analyze", payload)
        self.assertEqual(res.status, 200)
        joined = json.dumps(res.json["safeLimitsComparison"], ensure_ascii=False).lower()
        self.assertIn("high", joined)
        self.assertTrue("alkaline" in joined or "saline" in joined or "high" in joined)


class TestF4_3SoilCol3Recommendations(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()
        cls.meta = cls.server.client().get("/api/soil/metadata").json

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f4_3_deficit_soil_computes_fertilizers_and_savings(self) -> None:
        payload = make_soil_payload(
            self.meta,
            nitrogen=120,
            phosphorus=10,
            potassium=80,
            ph=6.8,
            ec=0.4,
            area=2.0,
            areaUnit="acres",
            targetCrop=pick_crop_id(self.meta, "Wheat"),
        )
        res = self.server.client().post("/api/soil/analyze", payload)
        self.assertEqual(res.status, 200)
        fert = res.json["recommendations"]["fertilizers"]
        for key in (
            "ureaKg",
            "ureaBags45kg",
            "dapKg",
            "dapBags50kg",
            "mopKg",
            "mopBags50kg",
            "chemicalSavedKg",
            "reductionPercent",
        ):
            self.assertGreater(fert[key], 0, f"Expected {key} > 0, got {fert[key]}")
        self.assertGreater(fert["blanketChemicalKg"], fert["recommendedChemicalKg"])
        self.assertAlmostEqual(fert["ureaBags45kg"], fert["ureaKg"] / 45.0, delta=0.15)
        self.assertAlmostEqual(fert["dapBags50kg"], fert["dapKg"] / 50.0, delta=0.15)
        self.assertAlmostEqual(fert["mopBags50kg"], fert["mopKg"] / 50.0, delta=0.15)
        self.assertAlmostEqual(
            fert["chemicalSavedKg"],
            fert["blanketChemicalKg"] - fert["recommendedChemicalKg"],
            delta=0.5,
        )
        expected_reduction_pct = 100.0 * fert["chemicalSavedKg"] / fert["blanketChemicalKg"]
        self.assertAlmostEqual(fert["reductionPercent"], expected_reduction_pct, delta=1.0)

    def test_f4_3_area_scaling_doubles_fertilizer_kg(self) -> None:
        base = make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=2.0, areaUnit="acres")
        doubled = make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=4.0, areaUnit="acres")
        r1 = self.server.client().post("/api/soil/analyze", base).json["recommendations"]["fertilizers"]
        r2 = self.server.client().post("/api/soil/analyze", doubled).json["recommendations"]["fertilizers"]
        for key in ("ureaKg", "dapKg", "mopKg", "chemicalSavedKg"):
            self.assertAlmostEqual(r2[key], 2.0 * r1[key], delta=0.25)

    def test_f4_3_hectare_to_acre_scaling(self) -> None:
        acre = make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=1.0, areaUnit="acre")
        hect = make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=1.0, areaUnit="hectare")
        r_acre = self.server.client().post("/api/soil/analyze", acre).json["recommendations"]["fertilizers"]
        r_hect = self.server.client().post("/api/soil/analyze", hect).json["recommendations"]["fertilizers"]
        ratio = r_hect["ureaKg"] / r_acre["ureaKg"]
        self.assertAlmostEqual(ratio, 2.471, delta=0.06)

    def test_f4_3_recommendations_actions_and_suitable_produce(self) -> None:
        res = self.server.client().post("/api/soil/analyze", make_soil_payload(self.meta))
        self.assertEqual(res.status, 200)
        recs = res.json["recommendations"]
        self.assertIsInstance(recs["actions"], list)
        self.assertGreater(len(recs["actions"]), 0)
        self.assertTrue(all(isinstance(a, str) and a.strip() for a in recs["actions"]))
        self.assertIsInstance(recs["suitableProduce"], list)
        self.assertGreater(len(recs["suitableProduce"]), 0)

    def test_f4_3_micronutrient_and_nano_urea_fields_present(self) -> None:
        res = self.server.client().post("/api/soil/analyze", make_soil_payload(self.meta))
        self.assertEqual(res.status, 200)
        fert = res.json["recommendations"]["fertilizers"]
        for key in ("limeKg", "gypsumKg", "zincSulphateKg", "nanoUreaBottles"):
            self.assertIn(key, fert)
            self.assertGreaterEqual(fert[key], 0)


class TestF4_4SoilAnalyticsDatabase(unittest.TestCase):
    def test_f4_4_save_soil_record_returns_201_ew_sh_id(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            res = client.post("/api/soil/records", make_soil_payload(meta))
            self.assertEqual(res.status, 201)
            self.assertTrue(str(res.json["recordId"]).startswith("EW-SH-"))
            self.assertIn("record", res.json)

    def test_f4_4_soil_analytics_db_and_json_created(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            rid = client.post("/api/soil/records", make_soil_payload(meta)).json["recordId"]
            db_path = srv.data_dir / "soil_analytics.db"
            json_path = srv.data_dir / "soil_analytics.json"
            self.assertTrue(db_path.is_file())
            self.assertTrue(json_path.is_file())
            db_dump = json.dumps(inspect_sqlite_db(srv.data_dir, "soil_analytics")["tables"], ensure_ascii=False)
            self.assertIn(rid, db_dump)
            raw_json = read_json_mirror_raw(srv.data_dir, "soil_analytics")
            self.assertIn("\n  ", raw_json)
            self.assertIn(rid, raw_json)

    def test_f4_4_admin_soil_records_and_summary(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            client.post("/api/soil/records", make_soil_payload(meta))
            admin = srv.client()
            self.assertEqual(admin.login_preset("admin").status, 200)
            res = admin.get("/api/admin/soil-records")
            self.assertEqual(res.status, 200)
            summary = res.json["summary"]
            for key in (
                "totalRecords",
                "avgNitrogen",
                "avgPhosphorus",
                "avgPotassium",
                "totalChemicalSavedKg",
                "topCrops",
            ):
                self.assertIn(key, summary)
            self.assertGreaterEqual(summary["totalRecords"], 1)
            self.assertGreaterEqual(len(res.json["records"]), 1)

    def test_f4_4_soil_records_persist_across_restart(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            rid = client.post("/api/soil/records", make_soil_payload(meta)).json["recordId"]
            srv.restart()
            admin = srv.client()
            admin.login_preset("admin")
            res = admin.get("/api/admin/soil-records")
            self.assertEqual(res.status, 200)
            ids = [r.get("recordId") or r.get("id") for r in res.json["records"]]
            self.assertIn(rid, ids)

    def test_f4_4_multiple_records_aggregate_summary(self) -> None:
        with EcoWingsServer() as srv:
            client = srv.client()
            meta = client.get("/api/soil/metadata").json
            r1 = client.post("/api/soil/records", make_soil_payload(meta, nitrogen=100)).json
            r2 = client.post("/api/soil/records", make_soil_payload(meta, nitrogen=200)).json
            admin = srv.client()
            admin.login_preset("admin")
            res = admin.get("/api/admin/soil-records")
            self.assertEqual(res.status, 200)
            summary = res.json["summary"]
            self.assertEqual(summary["totalRecords"], 2)
            self.assertAlmostEqual(summary["avgNitrogen"], 150.0, delta=0.1)
            s1 = r1["record"]["recommendations"]["fertilizers"]["chemicalSavedKg"]
            s2 = r2["record"]["recommendations"]["fertilizers"]["chemicalSavedKg"]
            self.assertAlmostEqual(summary["totalChemicalSavedKg"], s1 + s2, delta=0.2)


class TestF5_1PresetAccountsAndSession(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f5_1_auth_presets_returns_demo_accounts(self) -> None:
        res = self.server.client().get("/api/auth/presets")
        self.assertEqual(res.status, 200)
        emails = {p["email"] for p in res.json["presets"]}
        for acct in PRESETS.values():
            self.assertIn(acct["email"], emails)

    def test_f5_1_login_sets_httponly_cookie_and_returns_token(self) -> None:
        client = self.server.client(auth_mode="cookie")
        res = client.login_preset("farmer")
        self.assertEqual(res.status, 200)
        set_cookie_hdr = " ".join(client.last_set_cookies)
        self.assertIn("ecowings_session=", set_cookie_hdr)
        self.assertIn("httponly", set_cookie_hdr.lower())
        self.assertIn("samesite=lax", set_cookie_hdr.lower())
        self.assertTrue(res.json.get("token"))
        self.assertEqual(res.json["user"]["role"], "farmer")

    def test_f5_1_login_admin_and_expert_cookie_me(self) -> None:
        client = self.server.client(auth_mode="cookie")
        self.assertEqual(client.login_preset("admin").status, 200)
        self.assertEqual(client.me().json["user"]["role"], "admin")
        self.assertEqual(client.login_preset("expert").status, 200)
        self.assertEqual(client.me().json["user"]["role"], "expert")

    def test_f5_1_x_ecowings_token_header_auth(self) -> None:
        client = self.server.client(auth_mode="header")
        login_res = client.login_preset("expert")
        self.assertEqual(login_res.status, 200)
        self.assertEqual(len(client.jar), 0)
        me_res = client.me()
        self.assertEqual(me_res.status, 200)
        self.assertEqual(me_res.json["user"]["email"], PRESETS["expert"]["email"])

    def test_f5_1_logout_clears_session(self) -> None:
        client = self.server.client(auth_mode="cookie")
        client.login_preset("farmer")
        out_res = client.logout()
        self.assertEqual(out_res.status, 200)
        self.assertTrue(out_res.json.get("ok"))
        me_res = client.me()
        self.assertEqual(me_res.status, 200)
        self.assertIsNone(me_res.json["user"])


class TestF5_2ServerSideRBAC(unittest.TestCase):
    server: EcoWingsServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_f5_2_admin_cookie_accesses_all_admin_routes(self) -> None:
        admin = self.server.client(auth_mode="cookie")
        self.assertEqual(admin.login_preset("admin").status, 200)
        self.assertEqual(admin.get("/api/admin/bookings").status, 200)
        self.assertEqual(admin.get("/api/admin/soil-records").status, 200)

    def test_f5_2_admin_token_header_accesses_admin_routes(self) -> None:
        bid = self.server.client().post("/api/bookings", make_booking_payload()).json["bookingId"]
        admin = self.server.client(auth_mode="header")
        self.assertEqual(admin.login_preset("admin").status, 200)
        self.assertEqual(admin.get("/api/admin/bookings").status, 200)
        self.assertEqual(admin.patch(f"/api/admin/bookings/{bid}", {"status": "Contacted"}).status, 200)
        self.assertEqual(admin.get("/api/admin/soil-records").status, 200)

    def test_f5_2_farmer_and_public_can_submit_bookings_soil_forum(self) -> None:
        farmer = self.server.client()
        farmer.login_preset("farmer")
        meta = farmer.get("/api/soil/metadata").json
        self.assertEqual(farmer.post("/api/bookings", make_booking_payload()).status, 201)
        self.assertEqual(farmer.post("/api/soil/records", make_soil_payload(meta)).status, 201)
        self.assertEqual(
            farmer.post(
                "/api/forum/posts",
                {
                    "channelId": "pan-india",
                    "title": "Farmer public submission",
                    "body": "Valid post body",
                    "language": "en",
                    "cropTag": "Wheat",
                },
            ).status,
            201,
        )

    def test_f5_2_public_read_endpoints_open_unauthenticated(self) -> None:
        pub = self.server.client()
        health = pub.get("/api/health")
        self.assertEqual(health.status, 200)
        self.assertEqual(health.json.get("status"), "ok")
        self.assertEqual(set(health.json.get("databases", [])), {"bookings", "soil_analytics", "forum"})
        for path in (
            "/api/forum/channels",
            "/api/forum/posts?channel=pan-india",
            "/api/soil/metadata",
            "/api/soil/sensor-reading",
            "/api/auth/presets",
        ):
            with self.subTest(path=path):
                self.assertEqual(pub.get(path).status, 200)

    def test_f5_2_admin_logout_revokes_admin_access(self) -> None:
        admin = self.server.client(auth_mode="cookie")
        self.assertEqual(admin.login_preset("admin").status, 200)
        self.assertEqual(admin.get("/api/admin/bookings").status, 200)
        self.assertEqual(admin.logout().status, 200)
        self.assertEqual(admin.get("/api/admin/bookings").status, 401)
        self.assertEqual(admin.get("/api/admin/soil-records").status, 401)


if __name__ == "__main__":
    unittest.main()
