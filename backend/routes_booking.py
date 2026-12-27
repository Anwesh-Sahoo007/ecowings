"""Service booking and Admin/CRM API routes (Milestone 4)."""

from __future__ import annotations

import contextlib
import math
import re
import secrets
import sqlite3
import unicodedata
import urllib.parse
from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any

from backend.auth import require_admin
from backend.config import BOOKING_STATUSES, FORUM_CHANNELS, SERVICE_TYPES
from backend.db import DB_LOCKS, db_transaction, get_db_connection, sync_json_mirror, utc_now_iso

VALID_STATES_BY_LOWER: dict[str, str] = {
    ch["name"].lower(): ch["name"]
    for ch in FORUM_CHANNELS
    if ch.get("type") in ("state", "ut")
}

PHONE_RE = re.compile(r"^[6-9]\d{9}$", re.ASCII)
PINCODE_RE = re.compile(r"^[1-9]\d{5}$", re.ASCII)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$", re.ASCII)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", re.ASCII)
MAX_LAND_AREA_ACRES = 1_000_000.0


def _serialize_booking(row: Mapping[str, Any]) -> dict[str, Any]:
    service_type = str(row["service_type"])
    return {
        "id": row["id"],
        "fullName": row["full_name"],
        "phone": row["phone"],
        "email": row["email"],
        "state": row["state"],
        "district": row["district"],
        "village": row["village"],
        "pincode": row["pincode"],
        "coordinates": row["coordinates"],
        "landAreaAcres": row["land_area_acres"],
        "serviceType": service_type,
        "serviceLabel": SERVICE_TYPES.get(service_type, service_type),
        "preferredDate": row["preferred_date"],
        "targetCrop": row["target_crop"],
        "notes": row["notes"],
        "status": row["status"],
        "crmNotes": row["crm_notes"],
        "submittedByUserId": row["submitted_by_user_id"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def _generate_booking_id() -> str:
    today_stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"EW-BK-{today_stamp}-{secrets.token_hex(3).upper()}"


def _is_valid_utf8_text(value: str) -> bool:
    try:
        value.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _has_disallowed_control_chars(value: str, *, allow_newlines: bool) -> bool:
    for ch in value:
        if unicodedata.category(ch) == "Cc":
            if allow_newlines and ch in ("\n", "\r", "\t"):
                continue
            return True
    return False


def _has_format_chars(value: str) -> bool:
    return any(unicodedata.category(ch) == "Cf" for ch in value)


def _has_visible_chars(value: str) -> bool:
    return any(
        not ch.isspace() and unicodedata.category(ch) != "Cf"
        for ch in value
    )


def _validate_string_safety(
    raw: str,
    label: str,
    *,
    allow_newlines: bool = False,
    reject_format_chars: bool = False,
) -> str | None:
    if not _is_valid_utf8_text(raw):
        return f"{label} contains invalid Unicode characters."
    if _has_disallowed_control_chars(raw, allow_newlines=True):
        return f"{label} contains invalid control characters."
    if not allow_newlines and _has_disallowed_control_chars(raw, allow_newlines=False):
        return f"{label} cannot contain line breaks or tab characters."
    if reject_format_chars and _has_format_chars(raw):
        return f"{label} cannot contain invisible formatting characters."
    return None


def _validate_required_text(
    body: Mapping[str, Any],
    key: str,
    label: str,
    max_len: int,
    errors: dict[str, str],
) -> str:
    raw = body.get(key)
    if not isinstance(raw, str):
        errors[key] = f"{label} is required."
        return ""
    safety_err = _validate_string_safety(raw, label, allow_newlines=False)
    if safety_err:
        errors[key] = safety_err
        return ""
    cleaned = raw.strip()
    if not cleaned:
        errors[key] = f"{label} is required."
        return ""
    if not _has_visible_chars(cleaned):
        errors[key] = f"{label} must contain visible characters."
        return ""
    if len(cleaned) > max_len:
        errors[key] = f"{label} must be at most {max_len} characters."
        return ""
    return cleaned


def _validate_optional_text(
    body: Mapping[str, Any],
    key: str,
    label: str,
    max_len: int,
    errors: dict[str, str],
    *,
    allow_newlines: bool = False,
) -> str:
    raw = body.get(key)
    if raw is None:
        return ""
    if not isinstance(raw, str):
        errors[key] = f"{label} must be text."
        return ""
    safety_err = _validate_string_safety(raw, label, allow_newlines=allow_newlines)
    if safety_err:
        errors[key] = safety_err
        return ""
    cleaned = raw.strip()
    if len(cleaned) > max_len:
        errors[key] = f"{label} must be at most {max_len} characters."
        return ""
    return cleaned


def _validate_booking_payload(body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}

    full_name = _validate_required_text(body, "fullName", "Full name", 150, errors)

    raw_phone = body.get("phone")
    phone = ""
    if not isinstance(raw_phone, str):
        errors["phone"] = "10-digit Indian mobile number is required."
    else:
        safety_err = _validate_string_safety(
            raw_phone, "Mobile number", allow_newlines=False, reject_format_chars=True
        )
        if safety_err:
            errors["phone"] = safety_err
        else:
            phone = raw_phone.strip()
            if not phone:
                errors["phone"] = "10-digit Indian mobile number is required."
            elif not PHONE_RE.fullmatch(phone):
                errors["phone"] = "Enter a valid 10-digit Indian mobile number starting with 6-9."

    raw_email = body.get("email")
    email = ""
    if raw_email is not None:
        if not isinstance(raw_email, str):
            errors["email"] = "Email must be a valid email address."
        else:
            safety_err = _validate_string_safety(
                raw_email, "Email", allow_newlines=False, reject_format_chars=True
            )
            if safety_err:
                errors["email"] = safety_err
            else:
                email = raw_email.strip()
                if email:
                    if len(email) > 254 or ".." in email or not EMAIL_RE.fullmatch(email):
                        errors["email"] = "Enter a valid email address."

    raw_state = body.get("state")
    state = ""
    if not isinstance(raw_state, str):
        errors["state"] = "Select an Indian State or Union Territory."
    else:
        safety_err = _validate_string_safety(raw_state, "State", allow_newlines=False)
        if safety_err:
            errors["state"] = safety_err
        elif not raw_state.strip():
            errors["state"] = "Select an Indian State or Union Territory."
        else:
            canonical_state = VALID_STATES_BY_LOWER.get(raw_state.strip().lower())
            if not canonical_state:
                errors["state"] = "Select a valid Indian State or Union Territory."
            else:
                state = canonical_state

    district = _validate_required_text(body, "district", "District", 120, errors)
    village = _validate_required_text(body, "village", "Village / Town", 120, errors)

    raw_pincode = body.get("pincode")
    pincode = ""
    if not isinstance(raw_pincode, str):
        errors["pincode"] = "6-digit PIN code is required."
    else:
        safety_err = _validate_string_safety(
            raw_pincode, "PIN code", allow_newlines=False, reject_format_chars=True
        )
        if safety_err:
            errors["pincode"] = safety_err
        else:
            pincode = raw_pincode.strip()
            if not pincode:
                errors["pincode"] = "6-digit PIN code is required."
            elif not PINCODE_RE.fullmatch(pincode):
                errors["pincode"] = "Enter a valid 6-digit Indian PIN code (first digit 1-9)."

    coordinates = _validate_optional_text(
        body, "coordinates", "Coordinates", 120, errors, allow_newlines=False
    )

    raw_area = body.get("landAreaAcres")
    land_area_acres = 0.0
    area_val: float | None = None
    if raw_area is None or isinstance(raw_area, bool):
        errors["landAreaAcres"] = "Land area in acres must be a positive number."
    elif isinstance(raw_area, (int, float)):
        area_val = float(raw_area)
    elif isinstance(raw_area, str):
        safety_err = _validate_string_safety(
            raw_area, "Land area", allow_newlines=False, reject_format_chars=True
        )
        if safety_err:
            errors["landAreaAcres"] = safety_err
        else:
            stripped_area = raw_area.strip()
            if not stripped_area:
                errors["landAreaAcres"] = "Land area in acres is required."
            else:
                try:
                    area_val = float(stripped_area)
                except ValueError:
                    errors["landAreaAcres"] = "Land area in acres must be a valid number."
    else:
        errors["landAreaAcres"] = "Land area in acres must be a positive number."

    if area_val is not None:
        if not math.isfinite(area_val):
            errors["landAreaAcres"] = "Land area in acres must be greater than 0."
        elif area_val > MAX_LAND_AREA_ACRES:
            errors["landAreaAcres"] = "Land area in acres must be at most 1,000,000."
        else:
            rounded_area = round(area_val, 4)
            if rounded_area <= 0:
                errors["landAreaAcres"] = "Land area in acres must be at least 0.0001."
            else:
                land_area_acres = rounded_area

    raw_service = body.get("serviceType")
    service_type = ""
    if not isinstance(raw_service, str):
        errors["serviceType"] = "Service type is required."
    else:
        safety_err = _validate_string_safety(
            raw_service, "Service type", allow_newlines=False, reject_format_chars=True
        )
        if safety_err:
            errors["serviceType"] = safety_err
        else:
            candidate_service = raw_service.strip()
            if not candidate_service:
                errors["serviceType"] = "Service type is required."
            elif candidate_service not in SERVICE_TYPES:
                errors["serviceType"] = "Select a valid EcoWings service type."
            else:
                service_type = candidate_service

    raw_date = body.get("preferredDate")
    preferred_date = ""
    if not isinstance(raw_date, str):
        errors["preferredDate"] = "Preferred service date is required."
    else:
        safety_err = _validate_string_safety(
            raw_date, "Preferred date", allow_newlines=False, reject_format_chars=True
        )
        if safety_err:
            errors["preferredDate"] = safety_err
        else:
            candidate_date = raw_date.strip()
            if not candidate_date:
                errors["preferredDate"] = "Preferred service date is required."
            elif not DATE_RE.fullmatch(candidate_date):
                errors["preferredDate"] = "Preferred date must be in YYYY-MM-DD format."
            else:
                try:
                    parsed_date = date.fromisoformat(candidate_date)
                except ValueError:
                    errors["preferredDate"] = "Enter a valid calendar date in YYYY-MM-DD format."
                else:
                    if parsed_date < datetime.now(timezone.utc).date():
                        errors["preferredDate"] = "Preferred date cannot be in the past."
                    else:
                        preferred_date = candidate_date

    target_crop = _validate_required_text(body, "targetCrop", "Target crop", 100, errors)
    notes = _validate_optional_text(
        body, "notes", "Notes", 1000, errors, allow_newlines=True
    )

    cleaned = {
        "full_name": full_name,
        "phone": phone,
        "email": email,
        "state": state,
        "district": district,
        "village": village,
        "pincode": pincode,
        "coordinates": coordinates,
        "land_area_acres": land_area_acres,
        "service_type": service_type,
        "preferred_date": preferred_date,
        "target_crop": target_crop,
        "notes": notes,
    }
    return cleaned, errors


def handle_get(
    handler: Any,
    path: str,
    query: dict[str, list[str]],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle GET /api/bookings* and /api/admin/bookings* requests."""
    if path == "/api/admin/bookings" or path.startswith("/api/admin/bookings/"):
        err = require_admin(user)
        if err is not None:
            return err
    if path != "/api/admin/bookings":
        return None

    status_filter = (query.get("status") or [""])[0].strip()
    service_filter = (query.get("serviceType") or [""])[0].strip()
    state_filter = (query.get("state") or [""])[0].strip()
    q_filter = (query.get("q") or [""])[0].strip().casefold()

    with DB_LOCKS["bookings"]:
        with contextlib.closing(get_db_connection("bookings")) as conn:
            all_rows = conn.execute(
                "SELECT * FROM bookings ORDER BY created_at DESC, id ASC"
            ).fetchall()

    counts: dict[str, int] = {"total": len(all_rows), "filtered": 0}
    for st in BOOKING_STATUSES:
        counts[st] = 0
    for row in all_rows:
        row_status = str(row["status"])
        if row_status in counts:
            counts[row_status] += 1

    filtered_rows: list[sqlite3.Row] = []
    for row in all_rows:
        if status_filter and status_filter.lower() != "all":
            if str(row["status"]).lower() != status_filter.lower():
                continue
        if service_filter and service_filter.lower() != "all":
            if str(row["service_type"]) != service_filter:
                continue
        if state_filter and state_filter.lower() != "all":
            if str(row["state"]).lower() != state_filter.lower():
                continue
        if q_filter:
            service_label = SERVICE_TYPES.get(str(row["service_type"]), str(row["service_type"]))
            haystack = " ".join(
                (
                    str(row["id"]),
                    str(row["full_name"]),
                    str(row["phone"]),
                    str(row["email"]),
                    str(row["state"]),
                    str(row["district"]),
                    str(row["village"]),
                    str(row["pincode"]),
                    str(row["coordinates"]),
                    str(row["target_crop"]),
                    str(row["service_type"]),
                    service_label,
                    str(row["preferred_date"]),
                    str(row["status"]),
                    str(row["notes"]),
                    str(row["crm_notes"]),
                )
            ).casefold()
            if q_filter not in haystack:
                continue
        filtered_rows.append(row)

    counts["filtered"] = len(filtered_rows)
    return 200, {
        "bookings": [_serialize_booking(row) for row in filtered_rows],
        "counts": counts,
    }


def handle_post(
    handler: Any,
    path: str,
    body: dict[str, Any],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle POST /api/bookings* requests."""
    if path != "/api/bookings":
        return None
    if not isinstance(body, dict):
        return 400, {"error": "Request body must be a JSON object", "fields": {}}

    cleaned, errors = _validate_booking_payload(body)
    if errors:
        return 400, {
            "error": "Validation failed. Please correct the highlighted fields.",
            "fields": errors,
        }

    submitted_by = str(user["id"]) if isinstance(user, Mapping) and user.get("id") else ""
    now_iso = utc_now_iso()

    inserted_row: sqlite3.Row | None = None
    booking_id = ""
    with DB_LOCKS["bookings"]:
        with db_transaction("bookings") as conn:
            for attempt in range(5):
                candidate_id = _generate_booking_id()
                try:
                    conn.execute(
                        """
                        INSERT INTO bookings (
                            id, full_name, phone, email, state, district, village,
                            pincode, coordinates, land_area_acres, service_type,
                            preferred_date, target_crop, notes, status, crm_notes,
                            submitted_by_user_id, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            candidate_id,
                            cleaned["full_name"],
                            cleaned["phone"],
                            cleaned["email"],
                            cleaned["state"],
                            cleaned["district"],
                            cleaned["village"],
                            cleaned["pincode"],
                            cleaned["coordinates"],
                            cleaned["land_area_acres"],
                            cleaned["service_type"],
                            cleaned["preferred_date"],
                            cleaned["target_crop"],
                            cleaned["notes"],
                            "Pending",
                            "",
                            submitted_by,
                            now_iso,
                            now_iso,
                        ),
                    )
                    booking_id = candidate_id
                    break
                except sqlite3.IntegrityError:
                    if attempt == 4:
                        raise
            inserted_row = conn.execute(
                "SELECT * FROM bookings WHERE id = ?",
                (booking_id,),
            ).fetchone()
        sync_json_mirror("bookings")

    if inserted_row is None:
        return 500, {"error": "Failed to persist service booking"}

    return 201, {
        "bookingId": booking_id,
        "status": "Pending",
        "booking": _serialize_booking(inserted_row),
    }


def handle_patch(
    handler: Any,
    path: str,
    body: dict[str, Any],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle PATCH /api/bookings* and /api/admin/bookings* requests."""
    if path == "/api/admin/bookings" or path.startswith("/api/admin/bookings/"):
        err = require_admin(user)
        if err is not None:
            return err

    prefix = "/api/admin/bookings/"
    if not path.startswith(prefix):
        return None

    booking_id = urllib.parse.unquote(path[len(prefix) :]).strip()
    if not booking_id or "/" in booking_id:
        return None

    if not isinstance(body, dict):
        return 400, {"error": "Request body must be a JSON object", "fields": {}}

    has_status = "status" in body
    has_crm_notes = "crmNotes" in body
    if not has_status and not has_crm_notes:
        return 400, {
            "error": "Provide at least one updatable field ('status' or 'crmNotes')",
            "fields": {},
        }

    errors: dict[str, str] = {}
    new_status: str | None = None
    new_crm_notes: str | None = None

    if has_status:
        raw_status = body.get("status")
        if not isinstance(raw_status, str):
            errors["status"] = (
                f"Status must be one of: {', '.join(BOOKING_STATUSES)}."
            )
        else:
            safety_err = _validate_string_safety(raw_status, "Status", allow_newlines=False)
            if safety_err:
                errors["status"] = safety_err
            elif raw_status.strip() not in BOOKING_STATUSES:
                errors["status"] = (
                    f"Status must be one of: {', '.join(BOOKING_STATUSES)}."
                )
            else:
                new_status = raw_status.strip()

    if has_crm_notes:
        raw_crm_notes = body.get("crmNotes")
        if not isinstance(raw_crm_notes, str):
            errors["crmNotes"] = "CRM notes must be a text string."
        else:
            safety_err = _validate_string_safety(raw_crm_notes, "CRM notes", allow_newlines=True)
            if safety_err:
                errors["crmNotes"] = safety_err
            else:
                cleaned_notes = raw_crm_notes.strip()
                if len(cleaned_notes) > 2000:
                    errors["crmNotes"] = "CRM notes must be at most 2000 characters."
                else:
                    new_crm_notes = cleaned_notes

    if errors:
        return 400, {
            "error": "Validation failed. Please correct the highlighted fields.",
            "fields": errors,
        }

    updated_row: sqlite3.Row | None = None
    with DB_LOCKS["bookings"]:
        with db_transaction("bookings") as conn:
            existing = conn.execute(
                "SELECT * FROM bookings WHERE id = ?",
                (booking_id,),
            ).fetchone()
            if existing is None:
                return 404, {"error": f"Booking '{booking_id}' not found"}

            set_clauses: list[str] = []
            params: list[Any] = []
            if new_status is not None:
                set_clauses.append("status = ?")
                params.append(new_status)
            if new_crm_notes is not None:
                set_clauses.append("crm_notes = ?")
                params.append(new_crm_notes)
            set_clauses.append("updated_at = ?")
            params.append(utc_now_iso())
            params.append(booking_id)

            conn.execute(
                f"UPDATE bookings SET {', '.join(set_clauses)} WHERE id = ?",
                tuple(params),
            )
            updated_row = conn.execute(
                "SELECT * FROM bookings WHERE id = ?",
                (booking_id,),
            ).fetchone()
        sync_json_mirror("bookings")

    if updated_row is None:
        return 404, {"error": f"Booking '{booking_id}' not found"}

    return 200, {"booking": _serialize_booking(updated_row)}
