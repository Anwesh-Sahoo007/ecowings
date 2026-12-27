"""Contact, Investor Relations, Partnerships, and Admin Inquiry CRM API routes."""

from __future__ import annotations

import contextlib
import re
import secrets
import sqlite3
import unicodedata
import urllib.parse
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from backend.auth import require_admin
from backend.config import FORUM_CHANNELS, INQUIRY_STATUSES, INQUIRY_TYPES
from backend.db import DB_LOCKS, db_transaction, get_db_connection, sync_json_mirror, utc_now_iso

PHONE_RE = re.compile(r"^[6-9]\d{9}$", re.ASCII)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", re.ASCII)
PREFERRED_CONTACT_METHODS: frozenset[str] = frozenset({"email", "phone", "either"})

VALID_STATES_BY_LOWER: dict[str, str] = {
    ch["name"].lower(): ch["name"]
    for ch in FORUM_CHANNELS
    if ch.get("type") in ("state", "ut")
}


def _generate_inquiry_id() -> str:
    today_stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"EW-INQ-{today_stamp}-{secrets.token_hex(3).upper()}"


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


def _serialize_inquiry(row: Mapping[str, Any]) -> dict[str, Any]:
    inquiry_type = str(row["inquiry_type"])
    return {
        "id": row["id"],
        "fullName": row["full_name"],
        "organization": row["organization"],
        "email": row["email"],
        "phone": row["phone"],
        "inquiryType": inquiry_type,
        "inquiryLabel": INQUIRY_TYPES.get(inquiry_type, inquiry_type),
        "state": row["state"],
        "subject": row["subject"],
        "message": row["message"],
        "preferredContact": row["preferred_contact"],
        "status": row["status"],
        "crmNotes": row["crm_notes"],
        "submittedByUserId": row["submitted_by_user_id"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def handle_create_inquiry(
    body: dict[str, Any],
    user: dict[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    """POST /api/inquiries — validate and store a customer, investor, or partner inquiry."""
    errors: dict[str, str] = {}

    raw_name = body.get("fullName")
    full_name = raw_name.strip() if isinstance(raw_name, str) else ""
    if not full_name or not _has_visible_chars(full_name):
        errors["fullName"] = "Full name is required."
    else:
        err = _validate_string_safety(full_name, "Full name")
        if err:
            errors["fullName"] = err
        elif len(full_name) > 120:
            errors["fullName"] = "Full name must be 120 characters or fewer."

    raw_org = body.get("organization")
    organization = raw_org.strip() if isinstance(raw_org, str) else ""
    if raw_org is not None and not isinstance(raw_org, str):
        errors["organization"] = "Organization must be a string."
    elif organization:
        err = _validate_string_safety(organization, "Organization")
        if err:
            errors["organization"] = err
        elif len(organization) > 160:
            errors["organization"] = "Organization must be 160 characters or fewer."

    raw_email = body.get("email")
    email = raw_email.strip() if isinstance(raw_email, str) else ""
    if not email:
        errors["email"] = "Email address is required."
    else:
        err = _validate_string_safety(email, "Email", reject_format_chars=True)
        if err:
            errors["email"] = err
        elif len(email) > 160 or not EMAIL_RE.fullmatch(email):
            errors["email"] = "Please provide a valid email address."

    raw_phone = body.get("phone")
    phone = raw_phone.strip() if isinstance(raw_phone, str) else ""
    if raw_phone is not None and not isinstance(raw_phone, str):
        errors["phone"] = "Phone number must be a string."
    elif phone:
        err = _validate_string_safety(phone, "Phone number", reject_format_chars=True)
        if err:
            errors["phone"] = err
        elif not PHONE_RE.fullmatch(phone):
            errors["phone"] = "Phone number must be a valid 10-digit Indian mobile number starting with 6-9."

    raw_type = body.get("inquiryType")
    inquiry_type = raw_type.strip().lower() if isinstance(raw_type, str) else ""
    if inquiry_type not in INQUIRY_TYPES:
        errors["inquiryType"] = (
            f"Inquiry type must be one of: {', '.join(INQUIRY_TYPES.keys())}."
        )

    raw_state = body.get("state")
    state = ""
    if raw_state is not None and not isinstance(raw_state, str):
        errors["state"] = "State / Region must be a string."
    elif isinstance(raw_state, str) and raw_state.strip():
        candidate_state = raw_state.strip()
        err = _validate_string_safety(candidate_state, "State / Region")
        if err:
            errors["state"] = err
        else:
            canonical = VALID_STATES_BY_LOWER.get(candidate_state.lower())
            state = canonical if canonical else candidate_state[:80]

    raw_subject = body.get("subject")
    subject = raw_subject.strip() if isinstance(raw_subject, str) else ""
    if not subject or not _has_visible_chars(subject):
        errors["subject"] = "Subject is required."
    else:
        err = _validate_string_safety(subject, "Subject")
        if err:
            errors["subject"] = err
        elif len(subject) > 160:
            errors["subject"] = "Subject must be 160 characters or fewer."

    raw_message = body.get("message")
    message = raw_message.strip() if isinstance(raw_message, str) else ""
    if not message or not _has_visible_chars(message):
        errors["message"] = "Message is required."
    else:
        err = _validate_string_safety(message, "Message", allow_newlines=True)
        if err:
            errors["message"] = err
        elif len(message) < 10:
            errors["message"] = "Please share a bit more detail (at least 10 characters)."
        elif len(message) > 2500:
            errors["message"] = "Message must be 2500 characters or fewer."

    raw_pref = body.get("preferredContact")
    preferred_contact = raw_pref.strip().lower() if isinstance(raw_pref, str) and raw_pref.strip() else "email"
    if preferred_contact not in PREFERRED_CONTACT_METHODS:
        errors["preferredContact"] = "Preferred contact must be email, phone, or either."
    elif preferred_contact == "phone" and not phone:
        errors["phone"] = "Phone number is required when preferred contact is phone."

    if errors:
        first_msg = next(iter(errors.values()))
        return 400, {"error": first_msg, "errors": errors}

    inquiry_id = _generate_inquiry_id()
    now = utc_now_iso()
    submitted_by = str(user.get("id", "")) if user else ""

    with db_transaction("bookings") as conn:
        conn.execute(
            """
            INSERT INTO inquiries (
                id, full_name, organization, email, phone, inquiry_type,
                state, subject, message, preferred_contact, status, crm_notes,
                submitted_by_user_id, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'New', '', ?, ?, ?)
            """,
            (
                inquiry_id,
                full_name,
                organization,
                email,
                phone,
                inquiry_type,
                state,
                subject,
                message,
                preferred_contact,
                submitted_by,
                now,
                now,
            ),
        )
        created_row = conn.execute(
            "SELECT * FROM inquiries WHERE id = ?",
            (inquiry_id,),
        ).fetchone()
    sync_json_mirror("bookings")

    return 201, {
        "inquiry": _serialize_inquiry(created_row),
        "message": "Your inquiry has been received. The EcoWings team will reach out shortly.",
    }


def handle_admin_list_inquiries(
    query: dict[str, list[str]],
    user: dict[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    """GET /api/admin/inquiries — admin-only inquiry CRM queue."""
    auth_err = require_admin(user)
    if auth_err is not None:
        return auth_err

    status_filter = (query.get("status") or [""])[0].strip()
    type_filter = (query.get("type") or [""])[0].strip().lower()
    search_q = (query.get("q") or [""])[0].strip().lower()

    if status_filter and status_filter not in INQUIRY_STATUSES:
        return 400, {
            "error": f"Invalid status filter. Must be one of: {', '.join(INQUIRY_STATUSES)}."
        }
    if type_filter and type_filter not in INQUIRY_TYPES:
        return 400, {
            "error": f"Invalid type filter. Must be one of: {', '.join(INQUIRY_TYPES.keys())}."
        }

    with DB_LOCKS["bookings"]:
        with contextlib.closing(get_db_connection("bookings")) as conn:
            sql = "SELECT * FROM inquiries WHERE 1=1"
            params: list[Any] = []
            if status_filter:
                sql += " AND status = ?"
                params.append(status_filter)
            if type_filter:
                sql += " AND inquiry_type = ?"
                params.append(type_filter)
            sql += " ORDER BY created_at DESC, id ASC"
            rows = conn.execute(sql, params).fetchall()

    items = [_serialize_inquiry(r) for r in rows]
    if search_q:
        items = [
            item
            for item in items
            if search_q in item["id"].lower()
            or search_q in item["fullName"].lower()
            or search_q in item["organization"].lower()
            or search_q in item["email"].lower()
            or search_q in item["subject"].lower()
            or search_q in item["message"].lower()
            or search_q in item["state"].lower()
        ]

    return 200, {
        "count": len(items),
        "inquiries": items,
        "statuses": list(INQUIRY_STATUSES),
        "types": INQUIRY_TYPES,
    }


def handle_admin_update_inquiry(
    raw_inquiry_id: str,
    body: dict[str, Any],
    user: dict[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    """PATCH /api/admin/inquiries/<id> — admin-only status/CRM note update."""
    auth_err = require_admin(user)
    if auth_err is not None:
        return auth_err

    inquiry_id = urllib.parse.unquote(raw_inquiry_id).strip()
    if not inquiry_id:
        return 400, {"error": "Inquiry ID is required."}

    has_status = "status" in body
    has_notes = "crmNotes" in body
    if not has_status and not has_notes:
        return 400, {"error": "Provide at least 'status' or 'crmNotes' to update."}

    new_status: str | None = None
    if has_status:
        raw_status = body.get("status")
        if not isinstance(raw_status, str) or raw_status.strip() not in INQUIRY_STATUSES:
            return 400, {
                "error": f"Status must be one of: {', '.join(INQUIRY_STATUSES)}."
            }
        new_status = raw_status.strip()

    new_notes: str | None = None
    if has_notes:
        raw_notes = body.get("crmNotes")
        if not isinstance(raw_notes, str):
            return 400, {"error": "crmNotes must be a string."}
        err = _validate_string_safety(raw_notes.strip(), "CRM notes", allow_newlines=True)
        if err:
            return 400, {"error": err}
        if len(raw_notes.strip()) > 1000:
            return 400, {"error": "CRM notes must be 1000 characters or fewer."}
        new_notes = raw_notes.strip()

    now = utc_now_iso()
    with db_transaction("bookings") as conn:
        existing = conn.execute(
            "SELECT * FROM inquiries WHERE id = ?",
            (inquiry_id,),
        ).fetchone()
        if existing is None:
            return 404, {"error": f"Inquiry '{inquiry_id}' not found."}

        updated_status = new_status if new_status is not None else existing["status"]
        updated_notes = new_notes if new_notes is not None else existing["crm_notes"]
        conn.execute(
            """
            UPDATE inquiries
            SET status = ?, crm_notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (updated_status, updated_notes, now, inquiry_id),
        )
        updated_row = conn.execute(
            "SELECT * FROM inquiries WHERE id = ?",
            (inquiry_id,),
        ).fetchone()
    sync_json_mirror("bookings")

    return 200, {
        "inquiry": _serialize_inquiry(updated_row),
        "message": f"Inquiry {inquiry_id} updated.",
    }
