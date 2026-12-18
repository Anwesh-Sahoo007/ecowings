"""Tier 3 E2E Pairwise Combinatorial Tests (20 cross-feature tests)."""

from __future__ import annotations

import json
import time
import unittest
import urllib.parse

from tests.e2e.harness import (
    EcoWingsServer,
    MockSensorServer,
    PRESETS,
    PROJECT_ROOT,
    assert_db_isolation,
    extract_json_records,
    make_booking_payload,
    make_soil_payload,
    pick_crop_id,
    pick_soil_type_id,
    read_json_mirror,
    read_json_mirror_raw,
)


class TestTier3PairwiseCombinations(unittest.TestCase):
    server: EcoWingsServer
    meta: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = EcoWingsServer().start()
        cls.meta = cls.server.client().get("/api/soil/metadata").json

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.stop()

    def test_01_farmer_cookie_hindi_forum_post_leaves_other_dbs_untouched(self) -> None:
        with EcoWingsServer() as srv:
            farmer = srv.client(auth_mode="cookie")
            self.assertEqual(farmer.login_preset("farmer").status, 200)
            title = "पीएम किसान मिट्टी जांच चर्चा-T3"
            res = farmer.post(
                "/api/forum/posts",
                {
                    "channelId": "uttar-pradesh",
                    "title": title,
                    "body": "यूरिया की मात्रा कम करने के उपाय साझा करें।",
                    "language": "hi",
                    "cropTag": "Wheat",
                },
            )
            self.assertEqual(res.status, 201)
            self.assertEqual(res.json["post"]["authorRole"], "farmer")
            self.assertEqual(len(extract_json_records(read_json_mirror(srv.data_dir, "bookings"), ("bookings",))), 0)
            self.assertEqual(len(extract_json_records(read_json_mirror(srv.data_dir, "soil_analytics"), ("records",))), 0)
            assert_db_isolation(srv.data_dir, forum_markers=(title,))

    def test_02_expert_token_bilingual_reply_and_admin_bookings_403(self) -> None:
        expert = self.server.client(auth_mode="header")
        self.assertEqual(expert.login_preset("expert").status, 200)
        p = expert.post(
            "/api/forum/posts",
            {
                "channelId": "gujarat",
                "title": "Expert Bilingual Pairwise",
                "body": "मूंगफली में जिप्सम कब डालें?",
                "language": "hi",
                "cropTag": "Groundnut",
            },
        )
        self.assertEqual(p.status, 201)
        pid = p.json["post"]["id"]
        r = expert.post(
            f"/api/forum/posts/{pid}/replies",
            {"body": "Apply gypsum at flowering stage — फूल आने पर जिप्सम डालें।", "language": "hi"},
        )
        self.assertEqual(r.status, 201)
        self.assertEqual(r.json["reply"]["authorRole"], "expert")
        self.assertEqual(expert.get("/api/admin/bookings").status, 403)

    def test_03_admin_token_header_accesses_bookings_and_soil_records(self) -> None:
        admin = self.server.client(auth_mode="header")
        self.assertEqual(admin.login_preset("admin").status, 200)
        self.assertEqual(len(admin.jar), 0)
        self.assertEqual(admin.get("/api/admin/bookings").status, 200)
        self.assertEqual(admin.get("/api/admin/soil-records").status, 200)

    def test_04_anonymous_booking_201_and_admin_bookings_401(self) -> None:
        anon = self.server.client()
        b_res = anon.post("/api/bookings", make_booking_payload(fullName="Anon Farmer"))
        self.assertEqual(b_res.status, 201)
        self.assertEqual(anon.get("/api/admin/bookings").status, 401)

    def test_05_pan_india_english_post_search_and_role_filter(self) -> None:
        farmer = self.server.client()
        self.assertEqual(farmer.login_preset("farmer").status, 200)
        token = "PairwiseRustToken05"
        self.assertEqual(
            farmer.post(
                "/api/forum/posts",
                {
                    "channelId": "pan-india",
                    "title": f"{token} Advisory",
                    "body": "Yellow rust spotted in early wheat.",
                    "language": "en",
                    "cropTag": "Wheat",
                },
            ).status,
            201,
        )
        res = self.server.client().get(f"/api/forum/posts?channel=pan-india&q={token}&role=farmer")
        self.assertEqual(res.status, 200)
        posts = res.json["posts"]
        self.assertGreaterEqual(len(posts), 1)
        self.assertTrue(all(p["authorRole"] == "farmer" for p in posts))
        self.assertTrue(any(token in p["title"] for p in posts))

    def test_06_punjab_hindi_post_search_and_requery(self) -> None:
        client = self.server.client()
        kw = "पंजाबपीलातुंग06"
        res = client.post(
            "/api/forum/posts",
            {
                "channelId": "punjab",
                "title": f"गेहूँ में {kw} उपचार",
                "body": "सही स्प्रे समय बताएं।",
                "language": "hi",
                "cropTag": "Wheat",
            },
        )
        self.assertEqual(res.status, 201)
        q_res = client.get(f"/api/forum/posts?channel=punjab&q={urllib.parse.quote(kw)}")
        self.assertEqual(q_res.status, 200)
        self.assertTrue(any(kw in p["title"] for p in q_res.json["posts"]))

    def test_07_ut_channel_bilingual_reply_and_post_count_increment(self) -> None:
        client = self.server.client()
        channels = client.get("/api/forum/channels").json["channels"]
        ut = next(
            (c for c in channels if c["id"] in ("delhi", "jammu-and-kashmir", "chandigarh", "puducherry")),
            channels[-1],
        )
        ut_id = ut["id"]
        before = ut["postCount"]
        p_res = client.post(
            "/api/forum/posts",
            {
                "channelId": ut_id,
                "title": "UT Greenhouse Check",
                "body": "पॉलीहाउस नमी नियंत्रण",
                "language": "hi",
                "cropTag": "Tomato",
            },
        )
        self.assertEqual(p_res.status, 201)
        pid = p_res.json["post"]["id"]
        self.assertEqual(
            client.post(f"/api/forum/posts/{pid}/replies", {"body": "Maintain 65% RH / नमी 65% रखें", "language": "hi"}).status,
            201,
        )
        after = next(c["postCount"] for c in client.get("/api/forum/channels").json["channels"] if c["id"] == ut_id)
        self.assertEqual(after, before + 1)

    def test_08_soil_testing_booking_farmer_submit_admin_contacted_confirmed(self) -> None:
        farmer = self.server.client()
        farmer.login_preset("farmer")
        bid = farmer.post("/api/bookings", make_booking_payload(serviceType="soil_testing")).json["bookingId"]
        admin = self.server.client()
        admin.login_preset("admin")
        self.assertEqual(admin.patch(f"/api/admin/bookings/{bid}", {"status": "Contacted"}).json["booking"]["status"], "Contacted")
        self.assertEqual(admin.patch(f"/api/admin/bookings/{bid}", {"status": "Confirmed"}).json["booking"]["status"], "Confirmed")

    def test_09_drone_spraying_scheduled_completed_and_crm_notes_in_json(self) -> None:
        bid = self.server.client().post("/api/bookings", make_booking_payload(serviceType="drone_spraying")).json["bookingId"]
        admin = self.server.client()
        admin.login_preset("admin")
        admin.patch(f"/api/admin/bookings/{bid}", {"status": "Confirmed"})
        admin.patch(f"/api/admin/bookings/{bid}", {"status": "Scheduled"})
        note = "Drone team dispatched — ड्रोन टीम भेजी गई"
        done = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Completed", "crmNotes": note})
        self.assertEqual(done.status, 200)
        self.assertEqual(done.json["booking"]["status"], "Completed")
        raw = read_json_mirror_raw(self.server.data_dir, "bookings")
        self.assertIn(note, raw)
        self.assertIn("Completed", raw)

    def test_10_machinery_spraying_cancelled_isolated_from_soil_db(self) -> None:
        with EcoWingsServer() as srv:
            bid = srv.client().post("/api/bookings", make_booking_payload(serviceType="machinery_spraying")).json["bookingId"]
            admin = srv.client()
            admin.login_preset("admin")
            res = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Cancelled", "crmNotes": "Rescheduled"})
            self.assertEqual(res.status, 200)
            self.assertEqual(res.json["booking"]["status"], "Cancelled")
            assert_db_isolation(srv.data_dir, booking_ids=(bid,))

    def test_11_combo_booking_optional_fields_omitted_vs_provided_utf8(self) -> None:
        client = self.server.client()
        minimal = make_booking_payload(serviceType="combo_soil_and_spray")
        minimal.pop("email", None)
        minimal.pop("coordinates", None)
        minimal.pop("notes", None)
        r1 = client.post("/api/bookings", minimal)
        self.assertEqual(r1.status, 201)

        full = make_booking_payload(
            serviceType="combo_soil_and_spray",
            email="combo@ecowings.in",
            coordinates="28.61,77.20",
            notes="कॉम्बो बुकिंग प्राथमिकता",
        )
        r2 = client.post("/api/bookings", full)
        self.assertEqual(r2.status, 201)
        raw = read_json_mirror_raw(self.server.data_dir, "bookings")
        self.assertIn("कॉम्बो बुकिंग प्राथमिकता", raw)

    def test_12_sensor_unset_simulated_feeds_alluvial_wheat_acre_analyze(self) -> None:
        client = self.server.client()
        sensor = client.get("/api/soil/sensor-reading").json
        self.assertEqual(sensor["source"], "simulated")
        rd = sensor["reading"]
        payload = make_soil_payload(
            self.meta,
            mode="sensor",
            soilType=pick_soil_type_id(self.meta, "Alluvial"),
            targetCrop=pick_crop_id(self.meta, "Wheat"),
            area=2.0,
            areaUnit="acre",
            nitrogen=rd["nitrogen"],
            phosphorus=rd["phosphorus"],
            potassium=rd["potassium"],
            ph=rd["ph"],
            ec=rd["ec"],
            moisture=rd["moisture"],
            humidity=rd["humidity"],
            temperature=rd["temperature"],
        )
        an = client.post("/api/soil/analyze", payload)
        self.assertEqual(an.status, 200)
        self.assertEqual(len(an.json["safeLimitsComparison"]), 8)

    def test_13_sensor_unreachable_fast_fallback_and_record_save(self) -> None:
        with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": "http://127.0.0.1:9/sensor"}) as srv:
            client = srv.client()
            t0 = time.monotonic()
            sr = client.get("/api/soil/sensor-reading")
            elapsed = time.monotonic() - t0
            self.assertEqual(sr.status, 200)
            self.assertEqual(sr.json["source"], "simulated")
            self.assertLessEqual(elapsed, 3.0)
            meta = client.get("/api/soil/metadata").json
            rd = sr.json["reading"]
            save = client.post(
                "/api/soil/records",
                make_soil_payload(
                    meta,
                    mode="sensor",
                    nitrogen=rd["nitrogen"],
                    phosphorus=rd["phosphorus"],
                    potassium=rd["potassium"],
                    ph=rd["ph"],
                    ec=rd["ec"],
                    moisture=rd["moisture"],
                    humidity=rd["humidity"],
                    temperature=rd["temperature"],
                ),
            )
            self.assertEqual(save.status, 201)
            self.assertTrue(save.json["recordId"].startswith("EW-SH-"))

    def test_14_remote_mock_sensor_feeds_black_cotton_hectare_analyze(self) -> None:
        remote = {
            "nitrogen": 155,
            "phosphorus": 14,
            "potassium": 240,
            "ph": 7.6,
            "ec": 0.52,
            "moisture": 50,
            "humidity": 55,
            "temperature": 29,
            "soilType": "Black Cotton",
            "capturedAt": "2026-12-12T15:00:00Z",
        }
        with MockSensorServer(payload=remote) as mock:
            with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": mock.url}) as srv:
                client = srv.client()
                sr = client.get("/api/soil/sensor-reading")
                self.assertEqual(sr.status, 200)
                self.assertTrue(sr.json["remoteConfigured"])
                self.assertNotEqual(sr.json["source"], "simulated")
                meta = client.get("/api/soil/metadata").json
                rd = sr.json["reading"]
                an = client.post(
                    "/api/soil/analyze",
                    make_soil_payload(
                        meta,
                        mode="sensor",
                        soilType=pick_soil_type_id(meta, "Black"),
                        targetCrop=pick_crop_id(meta, "Cotton"),
                        area=1.0,
                        areaUnit="hectare",
                        nitrogen=rd["nitrogen"],
                        phosphorus=rd["phosphorus"],
                        potassium=rd["potassium"],
                        ph=rd["ph"],
                        ec=rd["ec"],
                        moisture=rd["moisture"],
                        humidity=rd["humidity"],
                        temperature=rd["temperature"],
                    ),
                )
                self.assertEqual(an.status, 200)
                self.assertGreater(an.json["recommendations"]["fertilizers"]["ureaKg"], 0)

    def test_15_manual_red_laterite_acidic_paddy_lime_recommendation(self) -> None:
        res = self.server.client().post(
            "/api/soil/analyze",
            make_soil_payload(
                self.meta,
                soilType=pick_soil_type_id(self.meta, "Red"),
                targetCrop=pick_crop_id(self.meta, "Rice"),
                nitrogen=130,
                phosphorus=12,
                potassium=95,
                ph=5.1,
                ec=0.3,
            ),
        )
        self.assertEqual(res.status, 200)
        self.assertGreater(res.json["recommendations"]["fertilizers"]["limeKg"], 0)
        joined = json.dumps(res.json["safeLimitsComparison"]).lower()
        self.assertTrue("acid" in joined or "low" in joined)

    def test_16_manual_saline_alkaline_sugarcane_gypsum_and_ec_warning(self) -> None:
        res = self.server.client().post(
            "/api/soil/analyze",
            make_soil_payload(
                self.meta,
                soilType=pick_soil_type_id(self.meta, "Arid"),
                targetCrop=pick_crop_id(self.meta, "Sugarcane"),
                nitrogen=180,
                phosphorus=16,
                potassium=160,
                ph=8.9,
                ec=4.2,
            ),
        )
        self.assertEqual(res.status, 200)
        self.assertEqual(res.json["inputs"]["soilType"], "Arid / Desert")
        self.assertGreater(res.json["recommendations"]["fertilizers"]["gypsumKg"], 0)
        joined = json.dumps(res.json["safeLimitsComparison"]).lower()
        self.assertTrue("salin" in joined or "high" in joined)

    def test_17_area_scaling_1_vs_5_acres_and_1_hectare_vs_2_47_acres(self) -> None:
        client = self.server.client()
        r1 = client.post("/api/soil/analyze", make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=1.0, areaUnit="acre")).json["recommendations"]["fertilizers"]
        r5 = client.post("/api/soil/analyze", make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=5.0, areaUnit="acres")).json["recommendations"]["fertilizers"]
        for key in ("ureaKg", "dapKg", "mopKg", "chemicalSavedKg"):
            self.assertAlmostEqual(r5[key], 5.0 * r1[key], delta=0.5)

        r_ha = client.post("/api/soil/analyze", make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=1.0, areaUnit="hectare")).json["recommendations"]["fertilizers"]
        r_247 = client.post("/api/soil/analyze", make_soil_payload(self.meta, nitrogen=120, phosphorus=10, potassium=80, area=2.471, areaUnit="acres")).json["recommendations"]["fertilizers"]
        for key in ("ureaKg", "dapKg", "mopKg"):
            self.assertAlmostEqual(r_ha[key], r_247[key], delta=0.5)

    def test_18_farmer_saves_soil_record_403_admin_reads_200_summary(self) -> None:
        farmer = self.server.client()
        farmer.login_preset("farmer")
        save = farmer.post("/api/soil/records", make_soil_payload(self.meta))
        self.assertEqual(save.status, 201)
        rid = save.json["recordId"]
        self.assertEqual(farmer.get("/api/admin/soil-records").status, 403)
        admin = self.server.client()
        admin.login_preset("admin")
        adm_res = admin.get("/api/admin/soil-records")
        self.assertEqual(adm_res.status, 200)
        self.assertGreaterEqual(adm_res.json["summary"]["totalRecords"], 1)
        self.assertTrue(any((r.get("recordId") or r.get("id")) == rid for r in adm_res.json["records"]))

    def test_19_role_switching_single_cookie_jar_exact_rbac_transitions(self) -> None:
        c = self.server.client(auth_mode="cookie")
        c.login_preset("farmer")
        self.assertEqual(c.get("/api/admin/bookings").status, 403)
        c.logout()
        self.assertEqual(c.get("/api/admin/bookings").status, 401)
        c.login_preset("admin")
        self.assertEqual(c.get("/api/admin/bookings").status, 200)
        c.logout()
        c.login_preset("mentor")
        self.assertEqual(c.get("/api/admin/bookings").status, 403)
        self.assertEqual(c.me().json["user"]["role"], PRESETS["mentor"]["role"])

    def test_20_landing_docs_and_clean_routes_consistency(self) -> None:
        vision = (PROJECT_ROOT / "VISION_AND_MISSION.md").read_text(encoding="utf-8")
        tech = (PROJECT_ROOT / "TECHNOLOGIES.md").read_text(encoding="utf-8")
        self.assertGreater(len(vision), 500)
        self.assertGreater(len(tech), 500)
        client = self.server.client()
        for path in ("/", "/index.html", "/soil-dashboard"):
            res = client.get(path)
            self.assertEqual(res.status, 200)
            self.assertIn("text/html", res.header("Content-Type").lower())
            self.assertIn("utf-8", res.header("Content-Type").lower())


if __name__ == "__main__":
    unittest.main()
