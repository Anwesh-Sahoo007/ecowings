"""Tier 4 E2E Real-World End-to-End Workflow Tests (8 scenarios)."""

from __future__ import annotations

import json
import subprocess
import unittest
import urllib.parse

from tests.e2e.harness import (
    EcoWingsServer,
    MockSensorServer,
    PRESETS,
    PROJECT_ROOT,
    assert_db_isolation,
    inspect_sqlite_db,
    make_booking_payload,
    make_soil_payload,
    pick_crop_id,
    pick_soil_type_id,
    read_json_mirror_raw,
)


class TestTier4RealWorldWorkflows(unittest.TestCase):
    def test_scenario_01_punjab_wheat_farmer_full_journey(self) -> None:
        with EcoWingsServer() as srv:
            farmer = srv.client(auth_mode="cookie")
            self.assertEqual(farmer.get("/").status, 200)
            self.assertEqual(farmer.get("/api/health").status, 200)

            meta = farmer.get("/api/soil/metadata").json
            sensor = farmer.get("/api/soil/sensor-reading").json
            self.assertEqual(sensor["source"], "simulated")
            rd = sensor["reading"]

            soil_payload = make_soil_payload(
                meta,
                mode="sensor",
                soilType=pick_soil_type_id(meta, "Alluvial"),
                targetCrop=pick_crop_id(meta, "Wheat"),
                area=4.5,
                areaUnit="acres",
                nitrogen=rd["nitrogen"],
                phosphorus=rd["phosphorus"],
                potassium=rd["potassium"],
                ph=rd["ph"],
                ec=rd["ec"],
                moisture=rd["moisture"],
                humidity=rd["humidity"],
                temperature=rd["temperature"],
            )
            self.assertEqual(farmer.post("/api/soil/analyze", soil_payload).status, 200)
            save_res = farmer.post("/api/soil/records", soil_payload)
            self.assertEqual(save_res.status, 201)
            soil_id = save_res.json["recordId"]

            book_res = farmer.post(
                "/api/bookings",
                make_booking_payload(
                    fullName="Gurpreet Singh Gill",
                    state="Punjab",
                    district="Ludhiana",
                    village="Mullanpur",
                    pincode="141101",
                    landAreaAcres=4.5,
                    serviceType="drone_spraying",
                    targetCrop="Wheat",
                ),
            )
            self.assertEqual(book_res.status, 201)
            booking_id = book_res.json["bookingId"]

            forum_title = "Punjab Wheat Drone Spraying Schedule 2026"
            forum_res = farmer.post(
                "/api/forum/posts",
                {
                    "channelId": "punjab",
                    "title": forum_title,
                    "body": "Booked 4.5 acre drone spraying after soil check.",
                    "language": "en",
                    "cropTag": "Wheat",
                },
            )
            self.assertEqual(forum_res.status, 201)

            admin = srv.client(auth_mode="cookie")
            self.assertEqual(admin.login_preset("admin").status, 200)
            bookings = admin.get("/api/admin/bookings").json["bookings"]
            records = admin.get("/api/admin/soil-records").json["records"]
            self.assertTrue(any((b.get("bookingId") or b.get("id")) == booking_id for b in bookings))
            self.assertTrue(any((r.get("recordId") or r.get("id")) == soil_id for r in records))
            assert_db_isolation(srv.data_dir, booking_ids=(booking_id,), soil_record_ids=(soil_id,), forum_markers=(forum_title,))

    def test_scenario_02_up_hindi_farmer_bilingual_forum_and_acidic_soil_remediation(self) -> None:
        with EcoWingsServer() as srv:
            farmer = srv.client()
            self.assertEqual(farmer.login_preset("farmer").status, 200)

            hi_title = "सीतापुर में अम्लीय मिट्टी और गेहूँ सलाह"
            hi_kw = "सीतापुर"
            p_res = farmer.post(
                "/api/forum/posts",
                {
                    "channelId": "uttar-pradesh",
                    "title": hi_title,
                    "body": "मेरी मिट्टी का pH 5.2 है और नाइट्रोजन कम है, क्या करें?",
                    "language": "hi",
                    "cropTag": "Wheat",
                },
            )
            self.assertEqual(p_res.status, 201)
            post_id = p_res.json["post"]["id"]

            expert = srv.client()
            self.assertEqual(expert.login_preset("expert").status, 200)
            r_res = expert.post(
                f"/api/forum/posts/{post_id}/replies",
                {
                    "body": "Apply agricultural lime before sowing — बुवाई से पहले कृषि चूना मिलाएं।",
                    "language": "hi",
                },
            )
            self.assertEqual(r_res.status, 201)
            self.assertEqual(r_res.json["reply"]["authorRole"], "expert")

            q_res = farmer.get(f"/api/forum/posts?channel=uttar-pradesh&q={urllib.parse.quote(hi_kw)}")
            self.assertEqual(q_res.status, 200)
            matched = next(p for p in q_res.json["posts"] if p["id"] == post_id)
            self.assertEqual(matched["title"], hi_title)
            self.assertEqual(len(matched["replies"]), 1)

            meta = farmer.get("/api/soil/metadata").json
            acidic_payload = make_soil_payload(
                meta,
                mode="manual",
                soilType=pick_soil_type_id(meta, "Red"),
                targetCrop=pick_crop_id(meta, "Wheat"),
                area=3.0,
                areaUnit="acres",
                nitrogen=110,
                phosphorus=10,
                potassium=90,
                ph=5.2,
                ec=0.35,
            )
            an = farmer.post("/api/soil/analyze", acidic_payload)
            self.assertEqual(an.status, 200)
            fert = an.json["recommendations"]["fertilizers"]
            self.assertGreater(fert["ureaKg"], 0)
            self.assertGreater(fert["limeKg"], 0)
            self.assertGreater(fert["reductionPercent"], 0)
            rec = farmer.post("/api/soil/records", acidic_payload)
            self.assertEqual(rec.status, 201)

    def test_scenario_03_maharashtra_cotton_manual_soil_and_machinery_crm_lifecycle(self) -> None:
        with EcoWingsServer() as srv:
            farmer = srv.client()
            farmer.login_preset("farmer")
            meta = farmer.get("/api/soil/metadata").json
            soil_res = farmer.post(
                "/api/soil/analyze",
                make_soil_payload(
                    meta,
                    mode="manual",
                    soilType=pick_soil_type_id(meta, "Black"),
                    targetCrop=pick_crop_id(meta, "Cotton"),
                    area=6.0,
                    areaUnit="acres",
                    nitrogen=170,
                    phosphorus=14,
                    potassium=210,
                    ph=7.4,
                    ec=0.5,
                ),
            )
            self.assertEqual(soil_res.status, 200)
            self.assertGreater(soil_res.json["recommendations"]["fertilizers"]["ureaKg"], 0)

            book = farmer.post(
                "/api/bookings",
                make_booking_payload(
                    fullName="Vilas Deshmukh",
                    phone="9822012345",
                    state="Maharashtra",
                    district="Nagpur",
                    village="Katol",
                    pincode="441302",
                    landAreaAcres=6.0,
                    serviceType="machinery_spraying",
                    targetCrop="Cotton",
                ),
            )
            self.assertEqual(book.status, 201)
            bid = book.json["bookingId"]

            admin = srv.client()
            admin.login_preset("admin")
            for st in ("Contacted", "Confirmed", "Scheduled", "Completed"):
                note = f"CRM transition to {st}"
                patch = admin.patch(f"/api/admin/bookings/{bid}", {"status": st, "crmNotes": note})
                self.assertEqual(patch.status, 200)
                self.assertEqual(patch.json["booking"]["status"], st)
                raw = read_json_mirror_raw(srv.data_dir, "bookings")
                self.assertIn(st, raw)
                self.assertIn(note, raw)

    def test_scenario_04_multi_user_concurrent_session_isolation_and_rbac(self) -> None:
        with EcoWingsServer() as srv:
            anon = srv.client()
            farmer = srv.client(auth_mode="cookie")
            expert = srv.client(auth_mode="header")
            admin = srv.client(auth_mode="cookie")

            self.assertEqual(farmer.login_preset("farmer").status, 200)
            self.assertEqual(expert.login_preset("expert").status, 200)
            self.assertEqual(admin.login_preset("admin").status, 200)

            self.assertEqual(anon.get("/api/admin/bookings").status, 401)
            self.assertEqual(anon.get("/api/admin/soil-records").status, 401)
            self.assertEqual(farmer.get("/api/admin/bookings").status, 403)
            self.assertEqual(farmer.get("/api/admin/soil-records").status, 403)
            self.assertEqual(expert.get("/api/admin/bookings").status, 403)
            self.assertEqual(expert.get("/api/admin/soil-records").status, 403)

            bid = farmer.post("/api/bookings", make_booking_payload(fullName="Concurrent Farmer")).json["bookingId"]
            meta = farmer.get("/api/soil/metadata").json
            sid = farmer.post("/api/soil/records", make_soil_payload(meta)).json["recordId"]

            self.assertEqual(farmer.me().json["user"]["role"], "farmer")
            self.assertEqual(expert.me().json["user"]["role"], "expert")
            self.assertEqual(admin.me().json["user"]["role"], "admin")

            adm_bookings = admin.get("/api/admin/bookings").json["bookings"]
            adm_soil = admin.get("/api/admin/soil-records").json["records"]
            self.assertTrue(any((b.get("bookingId") or b.get("id")) == bid for b in adm_bookings))
            self.assertTrue(any((r.get("recordId") or r.get("id")) == sid for r in adm_soil))

    def test_scenario_05_remote_sensor_to_fallback_to_manual_override_and_analytics(self) -> None:
        live_payload = {
            "nitrogen": 295,
            "phosphorus": 22,
            "potassium": 215,
            "ph": 6.6,
            "ec": 0.44,
            "moisture": 56,
            "humidity": 62,
            "temperature": 25.5,
            "soilType": "Alluvial",
            "capturedAt": "2026-12-12T16:00:00Z",
        }
        with MockSensorServer(payload=live_payload) as mock:
            with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": mock.url}) as srv_live:
                live_sr = srv_live.client().get("/api/soil/sensor-reading").json
                self.assertTrue(live_sr["remoteConfigured"])
                self.assertNotEqual(live_sr["source"], "simulated")
                self.assertEqual(live_sr["reading"]["nitrogen"], 295)

        with EcoWingsServer(extra_env={"ECOWINGS_SENSOR_URL": "http://127.0.0.1:9/sensor"}) as srv_fb:
            c = srv_fb.client()
            fb_sr = c.get("/api/soil/sensor-reading").json
            self.assertEqual(fb_sr["source"], "simulated")
            self.assertTrue(fb_sr["remoteConfigured"])

            meta = c.get("/api/soil/metadata").json
            manual_override = make_soil_payload(
                meta,
                mode="manual",
                targetCrop=pick_crop_id(meta, "Rice"),
                area=3.0,
                nitrogen=140,
                phosphorus=12,
                potassium=110,
                ph=6.4,
            )
            save = c.post("/api/soil/records", manual_override)
            self.assertEqual(save.status, 201)

            admin = srv_fb.client()
            admin.login_preset("admin")
            adm = admin.get("/api/admin/soil-records")
            self.assertEqual(adm.status, 200)
            summary = adm.json["summary"]
            self.assertEqual(summary["totalRecords"], 1)
            self.assertAlmostEqual(summary["avgNitrogen"], 140.0, delta=0.1)
            self.assertGreater(summary["totalChemicalSavedKg"], 0)
            self.assertTrue(len(summary["topCrops"]) >= 1)

    def test_scenario_06_server_restart_persistence_and_3db_cleanliness_audit(self) -> None:
        with EcoWingsServer() as srv:
            pub = srv.client()
            forum_title = "RestartAuditThread-2026"
            forum_reply = "रीस्टार्ट ऑडिट उत्तर सुरक्षित है।"
            p = pub.post(
                "/api/forum/posts",
                {"channelId": "pan-india", "title": forum_title, "body": "Restart test body", "language": "en"},
            )
            self.assertEqual(p.status, 201)
            pid = p.json["post"]["id"]
            self.assertEqual(
                pub.post(f"/api/forum/posts/{pid}/replies", {"body": forum_reply, "language": "hi"}).status,
                201,
            )

            bid = pub.post("/api/bookings", make_booking_payload(village="अलीगढ़")).json["bookingId"]
            meta = pub.get("/api/soil/metadata").json
            sid = pub.post("/api/soil/records", make_soil_payload(meta)).json["recordId"]

            srv.restart()

            posts = srv.client().get("/api/forum/posts?channel=pan-india").json["posts"]
            found_post = next((x for x in posts if x["id"] == pid), None)
            self.assertIsNotNone(found_post)
            self.assertTrue(any(r["body"] == forum_reply for r in found_post["replies"]))

            admin = srv.client()
            admin.login_preset("admin")
            self.assertTrue(
                any((b.get("bookingId") or b.get("id")) == bid for b in admin.get("/api/admin/bookings").json["bookings"])
            )
            self.assertTrue(
                any((r.get("recordId") or r.get("id")) == sid for r in admin.get("/api/admin/soil-records").json["records"])
            )

            for db_name in ("bookings", "soil_analytics", "forum"):
                info = inspect_sqlite_db(srv.data_dir, db_name)
                self.assertEqual(info["journal_mode"], "delete")
            assert_db_isolation(srv.data_dir, booking_ids=(bid,), soil_record_ids=(sid,), forum_markers=(forum_title,))

    def test_scenario_07_mentor_advisory_channel_discovery_and_booking_cancellation(self) -> None:
        with EcoWingsServer() as srv:
            mentor = srv.client()
            self.assertEqual(mentor.login_preset("mentor").status, 200)
            channels = mentor.get("/api/forum/channels").json["channels"]
            self.assertEqual(len(channels), 37)

            for ch_id in ("maharashtra", "gujarat"):
                posts = mentor.get(f"/api/forum/posts?channel={ch_id}").json["posts"]
                if posts:
                    target_id = posts[0]["id"]
                else:
                    target_id = mentor.post(
                        "/api/forum/posts",
                        {"channelId": ch_id, "title": f"Mentor Seed {ch_id}", "body": "Soil advice", "language": "en"},
                    ).json["post"]["id"]
                rep = mentor.post(
                    f"/api/forum/posts/{target_id}/replies",
                    {"body": f"Mentor advisory for {ch_id} — जैविक खाद मिलाएं।", "language": "hi"},
                )
                self.assertEqual(rep.status, 201)
                self.assertEqual(rep.json["reply"]["authorRole"], "mentor")

            farmer = srv.client()
            farmer.login_preset("farmer")
            bid = farmer.post("/api/bookings", make_booking_payload(serviceType="combo_soil_and_spray")).json["bookingId"]

            admin = srv.client()
            admin.login_preset("admin")
            cancel_note = "Farmer requested reschedule next month"
            c_res = admin.patch(f"/api/admin/bookings/{bid}", {"status": "Cancelled", "crmNotes": cancel_note})
            self.assertEqual(c_res.status, 200)
            self.assertEqual(c_res.json["booking"]["status"], "Cancelled")
            self.assertIn(cancel_note, read_json_mirror_raw(srv.data_dir, "bookings"))
            assert_db_isolation(srv.data_dir, booking_ids=(bid,))

    def test_scenario_08_headless_chrome_cdp_rendered_e2e(self) -> None:
        script_path = PROJECT_ROOT / "tests" / "e2e" / "verify_rendered_e2e.mjs"
        self.assertTrue(script_path.is_file(), f"Missing {script_path}")
        with EcoWingsServer() as srv:
            proc = subprocess.run(
                ["node", str(script_path), "--base-url", srv.base_url],
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"verify_rendered_e2e.mjs failed ({proc.returncode}).\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            report = json.loads(proc.stdout)
            self.assertEqual(report.get("status"), "PASS")
            for key in ("routes", "landingVisuals", "soilDashboard", "forumBilingualReload", "bookingAndRbac", "mobileRoutes"):
                self.assertIn(key, report.get("checks", {}))


if __name__ == "__main__":
    unittest.main()
