"""Milestone 5 tests: agronomy engine, ICAR safe limits, sensor fallback, Soil DB isolation, and Admin RBAC."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app import create_server
from backend import agronomy, config, db


class _MockSensorState:
    def __init__(self) -> None:
        self.status: int = 200
        self.raw_body: bytes = b"{}"
        self.delay_seconds: float = 0.0
        self.drip_interval: float = 0.0
        self.drip_chunk_size: int = 1


def _start_mock_sensor_server(state: _MockSensorState) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if state.delay_seconds > 0:
                time.sleep(state.delay_seconds)
            self.send_response(state.status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(state.raw_body)))
            self.end_headers()
            try:
                if state.drip_interval > 0:
                    step = max(1, state.drip_chunk_size)
                    for idx in range(0, len(state.raw_body), step):
                        self.wfile.write(state.raw_body[idx : idx + step])
                        self.wfile.flush()
                        time.sleep(state.drip_interval)
                else:
                    self.wfile.write(state.raw_body)
            except OSError:
                pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{srv.server_port}/sensor"
    return srv, thread, url


class EcoWingsSoilTests(unittest.TestCase):
    """Comprehensive verification for EcoWings Milestone 5 Soil Health Dashboard."""

    def setUp(self) -> None:
        self._orig_env = {
            "ECOWINGS_DATA_DIR": os.environ.get("ECOWINGS_DATA_DIR"),
            "ECOWINGS_PORT": os.environ.get("ECOWINGS_PORT"),
            "ECOWINGS_AUTH_SECRET": os.environ.get("ECOWINGS_AUTH_SECRET"),
            "ECOWINGS_SENSOR_URL": os.environ.get("ECOWINGS_SENSOR_URL"),
        }
        self._temp_dir = tempfile.TemporaryDirectory(prefix="ecowings_m5_test_")
        self.temp_data_dir = Path(self._temp_dir.name) / "data"
        os.environ["ECOWINGS_DATA_DIR"] = str(self.temp_data_dir)
        os.environ.pop("ECOWINGS_AUTH_SECRET", None)
        os.environ.pop("ECOWINGS_SENSOR_URL", None)
        self._default_data_existed_before = (config.BASE_DIR / "data").exists()

    def tearDown(self) -> None:
        for key, prev in self._orig_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        self._temp_dir.cleanup()

    def _base_payload(self, **overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "mode": "manual",
            "soilType": "Alluvial",
            "area": 2.0,
            "areaUnit": "acre",
            "targetCrop": "Wheat",
            "nitrogen": 320.0,
            "phosphorus": 18.0,
            "potassium": 200.0,
            "ph": 7.0,
            "ec": 0.45,
            "moisture": 45.0,
            "humidity": 55.0,
            "temperature": 25.0,
        }
        payload.update(overrides)
        return payload

    def _start_app(self) -> tuple[Any, threading.Thread, int]:
        server = create_server(port=0)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, port

    def _request_json(
        self,
        port: int,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        req_headers = dict(headers or {})
        raw_body: bytes | None = None
        if body is not None:
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
        conn = http.client.HTTPConnection(config.HOST, port, timeout=5)
        try:
            conn.request(method, path, body=raw_body, headers=req_headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8"))
        finally:
            conn.close()

    def test_metadata_canonical_types_aliases_and_safe_limit_boundaries(self) -> None:
        meta = agronomy.get_metadata()
        self.assertEqual(len(meta["soilTypes"]), 6)
        self.assertEqual(len(meta["crops"]), 10)
        self.assertEqual(len(meta["safeLimits"]), 8)

        soil_names = [s["name"] for s in meta["soilTypes"]]
        self.assertEqual(
            soil_names,
            [
                "Alluvial",
                "Black (Regur)",
                "Red",
                "Laterite",
                "Arid / Desert",
                "Forest & Mountain",
            ],
        )

        crop_names = [c["name"] for c in meta["crops"]]
        self.assertEqual(
            crop_names,
            [
                "Wheat",
                "Rice / Paddy",
                "Maize",
                "Cotton",
                "Sugarcane",
                "Chickpea (Chana)",
                "Mustard",
                "Soybean",
                "Tomato",
                "Groundnut",
            ],
        )

        # Alias normalization
        self.assertEqual(agronomy.resolve_soil_type("Alluvial Soil")["name"], "Alluvial")
        self.assertEqual(agronomy.resolve_soil_type("black cotton soil")["name"], "Black (Regur)")
        self.assertEqual(agronomy.resolve_soil_type("Red & Yellow Soil")["name"], "Red")
        self.assertEqual(
            agronomy.resolve_soil_type("Mountain / Forest Soil")["name"], "Forest & Mountain"
        )
        self.assertEqual(agronomy.resolve_crop("paddy")["name"], "Rice / Paddy")
        self.assertEqual(agronomy.resolve_crop("chana")["name"], "Chickpea (Chana)")

        # Category & source checks for 5 ICAR SHC + 3 Prototype Thresholds
        icar = [item for item in meta["safeLimits"] if item["category"] == "ICAR SHC Statutory"]
        proto = [
            item
            for item in meta["safeLimits"]
            if item["category"] == "Agronomic Prototype Threshold"
        ]
        self.assertEqual({i["key"] for i in icar}, {"nitrogen", "phosphorus", "potassium", "ph", "ec"})
        self.assertEqual({i["key"] for i in proto}, {"moisture", "humidity", "temperature"})

        # Exact boundary checks across all 8 parameters
        boundary_cases = [
            ("nitrogen", 279.9, "Low", "Low"),
            ("nitrogen", 280.0, "Optimal", "Optimal / Medium"),
            ("nitrogen", 560.0, "Optimal", "Optimal / Medium"),
            ("nitrogen", 560.1, "High", "High"),
            ("phosphorus", 9.9, "Low", "Low"),
            ("phosphorus", 10.0, "Optimal", "Optimal / Medium"),
            ("phosphorus", 25.0, "Optimal", "Optimal / Medium"),
            ("phosphorus", 25.1, "High", "High"),
            ("potassium", 119.9, "Low", "Low"),
            ("potassium", 120.0, "Optimal", "Optimal / Medium"),
            ("potassium", 280.0, "Optimal", "Optimal / Medium"),
            ("potassium", 280.1, "High", "High"),
            ("ph", 6.49, "Acidic", "Acidic"),
            ("ph", 6.5, "Optimal", "Optimal / Neutral"),
            ("ph", 7.5, "Optimal", "Optimal / Neutral"),
            ("ph", 7.51, "Alkaline", "Alkaline"),
            ("ec", 0.99, "Normal", "Normal"),
            ("ec", 1.0, "Critical", "Critical"),
            ("ec", 2.0, "Critical", "Critical"),
            ("ec", 2.01, "Injurious", "Injurious"),
            ("ec", 4.0, "Injurious", "Injurious"),
            ("ec", 4.01, "Saline", "Saline"),
            ("moisture", 29.9, "Low", "Low"),
            ("moisture", 30.0, "Optimal", "Optimal"),
            ("moisture", 60.0, "Optimal", "Optimal"),
            ("moisture", 60.1, "High", "High"),
            ("humidity", 39.9, "Low", "Low"),
            ("humidity", 40.0, "Optimal", "Optimal"),
            ("humidity", 70.0, "Optimal", "Optimal"),
            ("humidity", 70.1, "High", "High"),
            ("temperature", 17.9, "Low", "Low"),
            ("temperature", 18.0, "Optimal", "Optimal"),
            ("temperature", 32.0, "Optimal", "Optimal"),
            ("temperature", 32.1, "High", "High"),
        ]
        for key, value, exp_status, exp_label in boundary_cases:
            status, label, _sev, _guid = agronomy.classify_parameter(key, value)
            self.assertEqual(status, exp_status, f"{key}={value} expected {exp_status}, got {status}")
            self.assertEqual(label, exp_label, f"{key}={value} expected label {exp_label}, got {label}")

    def test_fertilizer_math_area_scaling_stbr_clamping_and_amendments(self) -> None:
        # 1. Exact DAP -> N deduction -> Urea -> MOP math for Wheat on 1 hectare, Low NPK
        res_ha = agronomy.analyze_soil(
            self._base_payload(
                area=1.0,
                areaUnit="hectare",
                targetCrop="Wheat",
                nitrogen=180.0,
                phosphorus=7.0,
                potassium=90.0,
            )
        )
        fert_ha = res_ha["recommendations"]["fertilizers"]
        # Wheat target: N=120, P=60, K=40; Low factor = 1.25 -> reqN=150, reqP=75, reqK=50
        expected_dap = 75.0 / 0.46
        expected_urea = (150.0 - expected_dap * 0.18) / 0.46
        expected_mop = 50.0 / 0.60
        self.assertAlmostEqual(fert_ha["dapKg"], expected_dap, delta=0.05)
        self.assertAlmostEqual(fert_ha["ureaKg"], expected_urea, delta=0.05)
        self.assertAlmostEqual(fert_ha["mopKg"], expected_mop, delta=0.05)
        self.assertAlmostEqual(fert_ha["ureaBags45kg"], fert_ha["ureaKg"] / 45.0, delta=0.02)
        self.assertAlmostEqual(fert_ha["dapBags50kg"], fert_ha["dapKg"] / 50.0, delta=0.02)
        self.assertAlmostEqual(fert_ha["mopBags50kg"], fert_ha["mopKg"] / 50.0, delta=0.02)
        self.assertGreater(fert_ha["blanketChemicalKg"], fert_ha["recommendedChemicalKg"])
        self.assertGreater(fert_ha["chemicalSavedKg"], 0.0)
        self.assertGreater(fert_ha["reductionPercent"], 0.0)

        # 2. Acre vs Hectare conversion (1 hectare == 1 / 0.404686 acres)
        res_acre = agronomy.analyze_soil(
            self._base_payload(
                area=1.0,
                areaUnit="acre",
                targetCrop="Wheat",
                nitrogen=180.0,
                phosphorus=7.0,
                potassium=90.0,
            )
        )
        fert_acre = res_acre["recommendations"]["fertilizers"]
        self.assertAlmostEqual(fert_ha["ureaKg"] / fert_acre["ureaKg"], 1.0 / 0.404686, delta=0.01)

        # 3. High N + Low P on Chickpea (low N target 20, P target 40): DAP N exceeds reqN -> Urea clamped to 0
        res_clamp = agronomy.analyze_soil(
            self._base_payload(
                area=2.0,
                areaUnit="acres",
                targetCrop="Chickpea (Chana)",
                nitrogen=650.0,  # High -> 0.65 factor -> reqN = 20*0.65*ha = 13*ha
                phosphorus=5.0,  # Low -> 1.25 factor -> reqP = 40*1.25*ha = 50*ha -> DAP N = 50/0.46*0.18*ha = 19.56*ha > 13*ha
                potassium=320.0,
            )
        )
        self.assertEqual(res_clamp["recommendations"]["fertilizers"]["ureaKg"], 0.0)
        self.assertEqual(res_clamp["recommendations"]["fertilizers"]["ureaBags45kg"], 0.0)
        self.assertEqual(res_clamp["recommendations"]["fertilizers"]["nanoUreaBottles"], 0.0)

        # 4. Acidic soil gets Lime (no Gypsum); Alkaline/Saline soil gets Gypsum (no Lime)
        acidic = agronomy.analyze_soil(
            self._base_payload(soilType="Laterite", ph=5.3, ec=0.3, moisture=50.0)
        )
        self.assertGreater(acidic["recommendations"]["fertilizers"]["limeKg"], 0.0)
        self.assertEqual(acidic["recommendations"]["fertilizers"]["gypsumKg"], 0.0)

        saline = agronomy.analyze_soil(
            self._base_payload(soilType="Arid / Desert", ph=8.4, ec=2.6, moisture=25.0)
        )
        self.assertEqual(saline["recommendations"]["fertilizers"]["limeKg"], 0.0)
        self.assertGreater(saline["recommendations"]["fertilizers"]["gypsumKg"], 0.0)

        # Suitable produce ranked 0-100 and actions populated
        produce = saline["recommendations"]["suitableProduce"]
        self.assertEqual(len(produce), 5)
        self.assertTrue(all(0 <= p["score"] <= 100 for p in produce))
        self.assertTrue(all(produce[i]["score"] >= produce[i + 1]["score"] for i in range(len(produce) - 1)))
        self.assertGreater(len(saline["recommendations"]["actions"]), 0)

    def test_invalid_inputs_rejected_with_400(self) -> None:
        server, thread, port = self._start_app()
        try:
            invalid_cases = [
                self._base_payload(area=0),
                self._base_payload(area=-2),
                self._base_payload(area=True),
                self._base_payload(nitrogen=-1),
                self._base_payload(phosphorus=False),
                self._base_payload(potassium="abc"),
                self._base_payload(ph=-0.1),
                self._base_payload(ph=14.1),
                self._base_payload(ec=-0.5),
                self._base_payload(moisture=101),
                self._base_payload(humidity=-5),
                self._base_payload(temperature=70),
                self._base_payload(soilType="Volcanic Mars"),
                self._base_payload(targetCrop="Dragonfruit"),
                self._base_payload(areaUnit="bigha"),
                self._base_payload(mode="drone"),
            ]
            for bad in invalid_cases:
                with self.assertRaises(ValueError):
                    agronomy.validate_soil_inputs(bad)
                status, data = self._request_json(port, "POST", "/api/soil/analyze", bad)
                self.assertEqual(status, 400, f"Expected 400 for {bad}, got {status}: {data}")
                self.assertIn("error", data)

            # Raw JSON NaN/Infinity strings/literals rejected via HTTP
            for raw_bad in (
                b'{"mode":"manual","soilType":"Alluvial","area":1,"areaUnit":"acre","targetCrop":"Wheat","nitrogen":NaN,"phosphorus":15,"potassium":150,"ph":7,"ec":0.5,"moisture":45,"humidity":55,"temperature":25}',
                b'{"mode":"manual","soilType":"Alluvial","area":1,"areaUnit":"acre","targetCrop":"Wheat","nitrogen":"Infinity","phosphorus":15,"potassium":150,"ph":7,"ec":0.5,"moisture":45,"humidity":55,"temperature":25}',
            ):
                conn = http.client.HTTPConnection(config.HOST, port, timeout=5)
                try:
                    conn.request(
                        "POST",
                        "/api/soil/analyze",
                        body=raw_bad,
                        headers={"Content-Type": "application/json"},
                    )
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 400)
                finally:
                    conn.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_remote_sensor_valid_timeout_malformed_and_simulated_fallback(self) -> None:
        server, thread, port = self._start_app()
        mock_state = _MockSensorState()
        mock_srv, mock_thread, mock_url = _start_mock_sensor_server(mock_state)
        try:
            # 1. Unconfigured ECOWINGS_SENSOR_URL -> simulated fallback
            os.environ.pop("ECOWINGS_SENSOR_URL", None)
            st, body = self._request_json(port, "GET", "/api/soil/sensor-reading?preset=laterite")
            self.assertEqual(st, 200)
            self.assertEqual(body["source"], "simulated")
            self.assertFalse(body["remoteConfigured"])
            self.assertEqual(body["reading"]["soilType"], "Laterite")

            # 2. Valid remote JSON
            mock_state.status = 200
            mock_state.delay_seconds = 0.0
            mock_state.raw_body = json.dumps(
                {
                    "nitrogen": 312.5,
                    "phosphorus": 22.0,
                    "potassium": 240.0,
                    "ph": 6.9,
                    "ec": 0.44,
                    "moisture": 52.0,
                    "humidity": 61.0,
                    "temperature": 27.0,
                    "soilType": "Alluvial",
                    "capturedAt": "2026-12-13T09:00:00Z",
                }
            ).encode("utf-8")
            os.environ["ECOWINGS_SENSOR_URL"] = mock_url
            st, body = self._request_json(port, "GET", "/api/soil/sensor-reading")
            self.assertEqual(st, 200)
            self.assertEqual(body["source"], "remote")
            self.assertTrue(body["remoteConfigured"])
            self.assertEqual(body["reading"]["nitrogen"], 312.5)

            # 3. Malformed JSON -> simulated fallback
            mock_state.raw_body = b"{not-json"
            st, body = self._request_json(port, "GET", "/api/soil/sensor-reading")
            self.assertEqual(st, 200)
            self.assertEqual(body["source"], "simulated")
            self.assertTrue(body["remoteConfigured"])

            # 4. Out-of-range pH -> simulated fallback
            mock_state.raw_body = json.dumps(
                {
                    "nitrogen": 300,
                    "phosphorus": 20,
                    "potassium": 200,
                    "ph": 99.0,
                    "ec": 0.4,
                    "moisture": 50,
                    "humidity": 60,
                    "temperature": 25,
                }
            ).encode("utf-8")
            st, body = self._request_json(port, "GET", "/api/soil/sensor-reading")
            self.assertEqual(st, 200)
            self.assertEqual(body["source"], "simulated")
            self.assertTrue(body["remoteConfigured"])

            # 5. HTTP 500 -> simulated fallback
            mock_state.status = 500
            mock_state.raw_body = b'{"error": "sensor down"}'
            st, body = self._request_json(port, "GET", "/api/soil/sensor-reading")
            self.assertEqual(st, 200)
            self.assertEqual(body["source"], "simulated")
            self.assertTrue(body["remoteConfigured"])

            # 6. Slow server (> 1.5s timeout) -> simulated fallback within 3s
            mock_state.status = 200
            mock_state.delay_seconds = 2.2
            mock_state.raw_body = b'{"nitrogen":300,"phosphorus":20,"potassium":200,"ph":7,"ec":0.5,"moisture":50,"humidity":60,"temperature":25}'
            t0 = time.monotonic()
            st, body = self._request_json(port, "GET", "/api/soil/sensor-reading")
            elapsed = time.monotonic() - t0
            self.assertEqual(st, 200)
            self.assertEqual(body["source"], "simulated")
            self.assertTrue(body["remoteConfigured"])
            self.assertLess(elapsed, 3.0)
        finally:
            mock_srv.shutdown()
            mock_srv.server_close()
            mock_thread.join(timeout=2)
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_soil_db_isolation_utf8_hindi_and_admin_rbac(self) -> None:
        server, thread, port = self._start_app()
        try:
            # 1. Serve /soil-dashboard & /js/soil-dashboard.js
            conn = http.client.HTTPConnection(config.HOST, port, timeout=5)
            try:
                conn.request("GET", "/soil-dashboard")
                html_resp = conn.getresponse()
                html_body = html_resp.read().decode("utf-8")
                self.assertEqual(html_resp.status, 200)
                self.assertIn("3-Column Soil Health Dashboard", html_body)

                conn.request("GET", "/js/soil-dashboard.js")
                js_resp = conn.getresponse()
                js_body = js_resp.read().decode("utf-8")
                self.assertEqual(js_resp.status, 200)
                self.assertIn("initSoilDashboard", js_body)
            finally:
                conn.close()

            # 2. Save two soil records (one with Hindi Devanagari farmerName & location)
            rec1_payload = self._base_payload(
                mode="sensor",
                sensorSource="simulated",
                soilType="Alluvial",
                targetCrop="Wheat",
                nitrogen=160.0,
                phosphorus=8.0,
                potassium=100.0,
                farmerName="रमेश कुमार",
                location="बाराबंकी, उत्तर प्रदेश",
            )
            st1, res1 = self._request_json(port, "POST", "/api/soil/records", rec1_payload)
            self.assertEqual(st1, 201)
            rid1 = res1["recordId"]
            self.assertTrue(rid1.startswith("EW-SH-"))
            self.assertEqual(res1["record"]["farmerName"], "रमेश कुमार")
            self.assertEqual(res1["record"]["location"], "बाराबंकी, उत्तर प्रदेश")

            rec2_payload = self._base_payload(
                mode="manual",
                sensorSource="manual",
                soilType="Black (Regur)",
                targetCrop="Cotton",
                nitrogen=300.0,
                phosphorus=18.0,
                potassium=240.0,
                farmerName="Meena Patel",
                location="Rajkot, Gujarat",
            )
            st2, res2 = self._request_json(port, "POST", "/api/soil/records", rec2_payload)
            self.assertEqual(st2, 201)
            rid2 = res2["recordId"]

            # 3. Verify Soil Analytics DB & UTF-8 JSON mirror, while bookings.json remains untouched (0)
            soil_json_raw = db.get_json_path("soil_analytics").read_text(encoding="utf-8")
            self.assertIn("रमेश कुमार", soil_json_raw)
            self.assertIn("बाराबंकी, उत्तर प्रदेश", soil_json_raw)
            soil_json = json.loads(soil_json_raw)
            self.assertEqual(soil_json["count"], 2)
            self.assertIsInstance(soil_json["records"][0]["safe_limits"], list)
            self.assertIsInstance(soil_json["records"][0]["recommendations"], dict)

            bookings_json = json.loads(db.get_json_path("bookings").read_text(encoding="utf-8"))
            self.assertEqual(bookings_json["count"], 0)

            with contextlib.closing(db.get_db_connection("soil_analytics")) as sql_conn:
                row_count = sql_conn.execute("SELECT COUNT(*) FROM soil_records").fetchone()[0]
                self.assertEqual(row_count, 2)

            # 4. Admin RBAC enforcement: 401 unauth, 403 non-admin, 200 admin
            st_unauth, _ = self._request_json(port, "GET", "/api/admin/soil-records")
            self.assertEqual(st_unauth, 401)

            for email, pwd in (
                ("ramesh.farmer@ecowings.in", "Farmer@123"),
                ("dr.patel@ecowings.in", "Expert@123"),
                ("meena.mentor@ecowings.in", "Mentor@123"),
            ):
                st_login, login_data = self._request_json(
                    port, "POST", "/api/auth/login", {"email": email, "password": pwd}
                )
                self.assertEqual(st_login, 200)
                st_forbidden, _ = self._request_json(
                    port,
                    "GET",
                    "/api/admin/soil-records",
                    headers={"X-EcoWings-Token": login_data["token"]},
                )
                self.assertEqual(st_forbidden, 403)

            st_adm_login, adm_data = self._request_json(
                port,
                "POST",
                "/api/auth/login",
                {"email": "admin.crm@ecowings.in", "password": "Admin@123"},
            )
            self.assertEqual(st_adm_login, 200)
            adm_headers = {"X-EcoWings-Token": adm_data["token"]}

            st_adm, adm_records = self._request_json(
                port, "GET", "/api/admin/soil-records", headers=adm_headers
            )
            self.assertEqual(st_adm, 200)
            summary = adm_records["summary"]
            self.assertEqual(summary["totalRecords"], 2)
            self.assertAlmostEqual(summary["avgNitrogen"], 230.0, delta=0.1)
            self.assertAlmostEqual(summary["avgPhosphorus"], 13.0, delta=0.1)
            self.assertAlmostEqual(summary["avgPotassium"], 170.0, delta=0.1)
            expected_saved = (
                res1["record"]["recommendations"]["fertilizers"]["chemicalSavedKg"]
                + res2["record"]["recommendations"]["fertilizers"]["chemicalSavedKg"]
            )
            self.assertAlmostEqual(summary["totalChemicalSavedKg"], expected_saved, delta=0.2)
            self.assertEqual(len(summary["topCrops"]), 2)

            returned_ids = {r["id"] for r in adm_records["records"]}
            self.assertEqual(returned_ids, {rid1, rid2})
            for rec in adm_records["records"]:
                self.assertIsInstance(rec["safe_limits"], list)
                self.assertIsInstance(rec["recommendations"], dict)

            # Admin filter by crop
            st_filt, filt_data = self._request_json(
                port, "GET", "/api/admin/soil-records?crop=Cotton", headers=adm_headers
            )
            self.assertEqual(st_filt, 200)
            self.assertEqual(len(filt_data["records"]), 1)
            self.assertEqual(filt_data["records"][0]["id"], rid2)

            if not self._default_data_existed_before:
                self.assertFalse((config.BASE_DIR / "data").exists())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_upper_bounds_control_chars_precision_and_slow_drip_sensor(self) -> None:
        # 1. Exact classification precision (ph=6.499 -> Acidic) & tiny area (0.001 acre -> non-zero kg)
        res_ph = agronomy.analyze_soil(self._base_payload(ph=6.499))
        ph_comp = next(c for c in res_ph["safeLimitsComparison"] if c["key"] == "ph")
        self.assertEqual(ph_comp["value"], 6.499)
        self.assertEqual(ph_comp["status"], "Acidic")

        res_tiny = agronomy.analyze_soil(
            self._base_payload(
                area=0.001,
                areaUnit="acre",
                targetCrop="Wheat",
                nitrogen=180.0,
                phosphorus=7.0,
                potassium=90.0,
            )
        )
        self.assertGreater(res_tiny["inputs"]["areaHectares"], 0.0)
        self.assertGreater(res_tiny["recommendations"]["fertilizers"]["ureaKg"], 0.0)
        self.assertGreater(res_tiny["recommendations"]["fertilizers"]["dapKg"], 0.0)

        # 2. Upper bounds (area: 1e308, 1000001; oversized N/P/K/EC) & control chars via HTTP
        server, thread, port = self._start_app()
        mock_state = _MockSensorState()
        mock_srv, mock_thread, mock_url = _start_mock_sensor_server(mock_state)
        try:
            oversized_cases = [
                self._base_payload(area=1e308),
                self._base_payload(area=1_000_001),
                self._base_payload(area=1_000_001, areaUnit="hectare"),
                self._base_payload(nitrogen=10_000.1),
                self._base_payload(phosphorus=5_000.1),
                self._base_payload(potassium=10_000.1),
                self._base_payload(ec=100.1),
            ]
            for bad_payload in oversized_cases:
                with self.assertRaises(ValueError):
                    agronomy.validate_soil_inputs(bad_payload)
                st_a, data_a = self._request_json(port, "POST", "/api/soil/analyze", bad_payload)
                self.assertEqual(st_a, 400, f"analyze expected 400 for {bad_payload}, got {st_a}")
                self.assertIn("error", data_a)

                st_r, data_r = self._request_json(port, "POST", "/api/soil/records", bad_payload)
                self.assertEqual(st_r, 400, f"records expected 400 for {bad_payload}, got {st_r}")
                self.assertIn("error", data_r)

            # Control characters in farmerName / location rejected with 400
            for ctrl_payload in (
                self._base_payload(farmerName="Ramesh\x00Kumar"),
                self._base_payload(location="Barabanki\x00UP"),
                self._base_payload(farmerName="Bell\x07User"),
                self._base_payload(location="Esc\x1bLoc"),
            ):
                st_ctrl, data_ctrl = self._request_json(
                    port, "POST", "/api/soil/records", ctrl_payload
                )
                self.assertEqual(st_ctrl, 400, f"expected 400 for control char: {ctrl_payload}")
                self.assertIn("error", data_ctrl)

            # Valid record persists cleanly and soil_analytics.json has zero NaN/Infinity constants
            st_ok, ok_data = self._request_json(
                port,
                "POST",
                "/api/soil/records",
                self._base_payload(farmerName="Sita Devi", location="Lucknow, UP"),
            )
            self.assertEqual(st_ok, 201)
            self.assertTrue(ok_data["recordId"].startswith("EW-SH-"))

            def _reject_nonfinite(constant: str) -> Any:
                raise ValueError(f"Invalid JSON constant: {constant}")

            mirror_raw = db.get_json_path("soil_analytics").read_text(encoding="utf-8")
            parsed_mirror = json.loads(mirror_raw, parse_constant=_reject_nonfinite)
            self.assertEqual(parsed_mirror["count"], 1)

            # 3. Slow-drip remote sensor mock (1 byte every 0.4s) falls back within < 2.0s
            mock_state.status = 200
            mock_state.delay_seconds = 0.0
            mock_state.drip_interval = 0.4
            mock_state.drip_chunk_size = 1
            mock_state.raw_body = (
                b'{"nitrogen":300,"phosphorus":20,"potassium":200,'
                b'"ph":7.0,"ec":0.5,"moisture":50,"humidity":60,"temperature":25}'
            )
            os.environ["ECOWINGS_SENSOR_URL"] = mock_url
            t0 = time.monotonic()
            st_drip, drip_body = self._request_json(port, "GET", "/api/soil/sensor-reading")
            elapsed = time.monotonic() - t0
            self.assertEqual(st_drip, 200)
            self.assertEqual(drip_body["source"], "simulated")
            self.assertTrue(drip_body["remoteConfigured"])
            self.assertLess(elapsed, 2.0)
        finally:
            mock_srv.shutdown()
            mock_srv.server_close()
            mock_thread.join(timeout=2)
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
