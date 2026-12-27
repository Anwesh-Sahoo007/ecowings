"""Soil health analytics and Admin/CRM soil record API routes (Milestone 5)."""

from __future__ import annotations

import contextlib
import json
import secrets
import sqlite3
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from backend import agronomy
from backend.auth import require_admin
from backend.db import (
    DB_LOCKS,
    db_transaction,
    get_db_connection,
    sync_json_mirror,
    utc_now_iso,
)

VALID_SENSOR_SOURCES: frozenset[str] = frozenset({"manual", "simulated", "remote"})


def _generate_record_id() -> str:
    today_stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"EW-SH-{today_stamp}-{secrets.token_hex(3).upper()}"


def _parse_json_field(raw: Any, default: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _serialize_soil_record(row: Mapping[str, Any]) -> dict[str, Any]:
    record_id = str(row["id"])
    return {
        "id": record_id,
        "recordId": record_id,
        "farmerName": str(row["farmer_name"]),
        "location": str(row["location"]),
        "mode": str(row["mode"]),
        "sensorSource": str(row["sensor_source"]),
        "soilType": str(row["soil_type"]),
        "area": float(row["area"]),
        "areaUnit": str(row["area_unit"]),
        "areaAcres": float(row["area_acres"]),
        "targetCrop": str(row["target_crop"]),
        "nitrogen": float(row["nitrogen"]),
        "phosphorus": float(row["phosphorus"]),
        "potassium": float(row["potassium"]),
        "ph": float(row["ph"]),
        "ec": float(row["ec"]),
        "moisture": float(row["moisture"]),
        "humidity": float(row["humidity"]),
        "temperature": float(row["temperature"]),
        "safe_limits": _parse_json_field(row["safe_limits_json"], []),
        "recommendations": _parse_json_field(row["recommendations_json"], {}),
        "chemicalSavedKg": float(row["chemical_saved_kg"]),
        "reductionPercent": float(row["reduction_percent"]),
        "submittedByUserId": str(row["submitted_by_user_id"]),
        "createdAt": str(row["created_at"]),
    }


def _build_admin_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    if total == 0:
        return {
            "totalRecords": 0,
            "avgNitrogen": 0.0,
            "avgPhosphorus": 0.0,
            "avgPotassium": 0.0,
            "totalChemicalSavedKg": 0.0,
            "avgReductionPercent": 0.0,
            "topCrops": [],
        }

    avg_n = round(sum(r["nitrogen"] for r in records) / total, 2)
    avg_p = round(sum(r["phosphorus"] for r in records) / total, 2)
    avg_k = round(sum(r["potassium"] for r in records) / total, 2)
    total_saved = round(sum(r["chemicalSavedKg"] for r in records), 2)
    avg_reduction = round(sum(r["reductionPercent"] for r in records) / total, 2)

    crop_counts = Counter(r["targetCrop"] for r in records if r.get("targetCrop"))
    top_crops = [
        {"crop": crop_name, "count": count}
        for crop_name, count in sorted(crop_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "totalRecords": total,
        "avgNitrogen": avg_n,
        "avgPhosphorus": avg_p,
        "avgPotassium": avg_k,
        "totalChemicalSavedKg": total_saved,
        "avgReductionPercent": avg_reduction,
        "topCrops": top_crops,
    }


def _validate_optional_text(body: Mapping[str, Any], key: str, max_len: int) -> str:
    raw = body.get(key)
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ValueError(f"{key} must be a text string.")
    if "\x00" in raw:
        raise ValueError(f"{key} contains invalid null byte.")
    try:
        raw.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{key} contains invalid UTF-8 surrogate characters.") from exc
    for ch in raw:
        code = ord(ch)
        if (code < 0x20 and ch not in ("\t", "\n", "\r")) or code == 0x7F:
            raise ValueError(f"{key} contains invalid control characters.")
    cleaned = raw.strip()
    if len(cleaned) > max_len:
        raise ValueError(f"{key} must be at most {max_len} characters.")
    return cleaned


def handle_get(
    handler: Any,
    path: str,
    query: dict[str, list[str]],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle GET /api/soil* and /api/admin/soil-records* requests."""
    if path == "/api/admin/soil-records" or path.startswith("/api/admin/soil-records/"):
        err = require_admin(user)
        if err is not None:
            return err
        if path != "/api/admin/soil-records":
            return None

        crop_filter = (query.get("crop") or [""])[0].strip()
        soil_filter = (query.get("soilType") or [""])[0].strip()
        mode_filter = (query.get("mode") or [""])[0].strip()
        q_filter = (query.get("q") or [""])[0].strip().casefold()

        with DB_LOCKS["soil_analytics"]:
            with contextlib.closing(get_db_connection("soil_analytics")) as conn:
                rows = conn.execute(
                    "SELECT * FROM soil_records ORDER BY created_at DESC, id ASC"
                ).fetchall()

        records: list[dict[str, Any]] = []
        for row in rows:
            serialized = _serialize_soil_record(row)
            if crop_filter and crop_filter.lower() != "all":
                if serialized["targetCrop"].lower() != crop_filter.lower():
                    continue
            if soil_filter and soil_filter.lower() != "all":
                if serialized["soilType"].lower() != soil_filter.lower():
                    continue
            if mode_filter and mode_filter.lower() != "all":
                if serialized["mode"].lower() != mode_filter.lower():
                    continue
            if q_filter:
                haystack = " ".join(
                    (
                        serialized["id"],
                        serialized["farmerName"],
                        serialized["location"],
                        serialized["soilType"],
                        serialized["targetCrop"],
                        serialized["mode"],
                        serialized["sensorSource"],
                    )
                ).casefold()
                if q_filter not in haystack:
                    continue
            records.append(serialized)

        return 200, {
            "summary": _build_admin_summary(records),
            "records": records,
        }

    if path == "/api/soil/metadata":
        return 200, agronomy.get_metadata()

    if path == "/api/soil/sensor-reading":
        preset = (query.get("preset") or [""])[0]
        return 200, agronomy.get_sensor_reading(preset=preset)

    return None


def handle_post(
    handler: Any,
    path: str,
    body: dict[str, Any],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle POST /api/soil* requests."""
    if path == "/api/soil/analyze":
        if not isinstance(body, dict):
            return 400, {"error": "Request body must be a JSON object"}
        try:
            analysis = agronomy.analyze_soil(body)
        except ValueError as exc:
            return 400, {"error": str(exc)}
        return 200, analysis

    if path == "/api/soil/records":
        if not isinstance(body, dict):
            return 400, {"error": "Request body must be a JSON object"}
        try:
            analysis = agronomy.analyze_soil(body)
            farmer_name = _validate_optional_text(body, "farmerName", 150)
            location = _validate_optional_text(body, "location", 200)
            raw_source = body.get("sensorSource")
            mode = analysis["inputs"]["mode"]
            if raw_source is None or (isinstance(raw_source, str) and not raw_source.strip()):
                sensor_source = "manual" if mode == "manual" else "simulated"
            elif isinstance(raw_source, str) and raw_source.strip().lower() in VALID_SENSOR_SOURCES:
                sensor_source = raw_source.strip().lower()
                if mode == "manual" and sensor_source != "manual":
                    raise ValueError("sensorSource must be 'manual' when mode is 'manual'.")
                if mode == "sensor" and sensor_source == "manual":
                    raise ValueError("sensorSource cannot be 'manual' when mode is 'sensor'.")
            else:
                raise ValueError(
                    "sensorSource must be one of: manual, simulated, remote."
                )
        except ValueError as exc:
            return 400, {"error": str(exc)}

        if not farmer_name and isinstance(user, Mapping) and user.get("name"):
            farmer_name = str(user["name"])

        inputs = analysis["inputs"]
        comparisons = analysis["safeLimitsComparison"]
        recommendations = analysis["recommendations"]
        fertilizers = recommendations["fertilizers"]

        try:
            safe_limits_json = json.dumps(comparisons, ensure_ascii=False, allow_nan=False)
            recommendations_json = json.dumps(recommendations, ensure_ascii=False, allow_nan=False)
        except ValueError as exc:
            return 400, {"error": f"Non-finite value in soil analysis: {exc}"}
        submitted_by = str(user["id"]) if isinstance(user, Mapping) and user.get("id") else ""
        created_at = utc_now_iso()

        inserted_row: sqlite3.Row | None = None
        record_id = ""
        with DB_LOCKS["soil_analytics"]:
            with db_transaction("soil_analytics") as conn:
                for attempt in range(5):
                    candidate_id = _generate_record_id()
                    try:
                        conn.execute(
                            """
                            INSERT INTO soil_records (
                                id, farmer_name, location, mode, sensor_source,
                                soil_type, area, area_unit, area_acres, target_crop,
                                nitrogen, phosphorus, potassium, ph, ec,
                                moisture, humidity, temperature,
                                safe_limits_json, recommendations_json,
                                chemical_saved_kg, reduction_percent,
                                submitted_by_user_id, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                candidate_id,
                                farmer_name,
                                location,
                                inputs["mode"],
                                sensor_source,
                                inputs["soilType"],
                                inputs["area"],
                                inputs["areaUnit"],
                                inputs["areaAcres"],
                                inputs["targetCrop"],
                                inputs["nitrogen"],
                                inputs["phosphorus"],
                                inputs["potassium"],
                                inputs["ph"],
                                inputs["ec"],
                                inputs["moisture"],
                                inputs["humidity"],
                                inputs["temperature"],
                                safe_limits_json,
                                recommendations_json,
                                fertilizers["chemicalSavedKg"],
                                fertilizers["reductionPercent"],
                                submitted_by,
                                created_at,
                            ),
                        )
                        record_id = candidate_id
                        break
                    except sqlite3.IntegrityError:
                        if attempt == 4:
                            raise
                inserted_row = conn.execute(
                    "SELECT * FROM soil_records WHERE id = ?",
                    (record_id,),
                ).fetchone()
            sync_json_mirror("soil_analytics")

        if inserted_row is None:
            return 500, {"error": "Failed to persist soil analytics record"}

        return 201, {
            "recordId": record_id,
            "record": _serialize_soil_record(inserted_row),
        }

    return None
