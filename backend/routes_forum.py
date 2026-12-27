"""Community forum API routes: 37 Pan-India & State/UT channels, bilingual EN/HI posts & replies."""

from __future__ import annotations

import contextlib
import re
import secrets
import sqlite3
import urllib.parse
from typing import Any

from backend import config, db

_SINGLE_POST_RE = re.compile(r"^/api/forum/posts/([^/]+)$")
_POST_REPLIES_RE = re.compile(r"^/api/forum/posts/([^/]+)/replies$")

MAX_TITLE_LEN = 200
MAX_BODY_LEN = 5000
MAX_CROP_TAG_LEN = 80
MAX_AUTHOR_NAME_LEN = 100
GUEST_ALLOWED_ROLES: tuple[str, ...] = ("farmer", "expert", "mentor", "stakeholder")


def _serialize_reply(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "postId": row["post_id"],
        "body": row["body"],
        "language": row["language"],
        "authorName": row["author_name"],
        "authorRole": row["author_role"],
        "createdAt": row["created_at"],
    }


def _serialize_post(
    row: sqlite3.Row | dict[str, Any],
    replies: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": row["id"],
        "channelId": row["channel_id"],
        "title": row["title"],
        "body": row["body"],
        "language": row["language"],
        "cropTag": row["crop_tag"],
        "authorName": row["author_name"],
        "authorRole": row["author_role"],
        "createdAt": row["created_at"],
        "replies": replies,
    }


def _validate_utf8_str(raw: Any, label: str) -> str | None:
    if not isinstance(raw, str):
        return f"{label} must be a string"
    if "\x00" in raw:
        return f"{label} contains invalid null byte"
    try:
        raw.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return f"{label} contains invalid UTF-8 surrogate characters"
    return None


def _validate_required_str(
    body: dict[str, Any],
    field: str,
    max_len: int,
    label: str,
) -> tuple[str | None, str | None]:
    raw = body.get(field)
    if not isinstance(raw, str):
        return None, f"{label} must be a non-empty string"
    err = _validate_utf8_str(raw, label)
    if err is not None:
        return None, err
    cleaned = raw.strip()
    if not cleaned:
        return None, f"{label} is required and cannot be empty"
    if len(cleaned) > max_len:
        return None, f"{label} must be at most {max_len} characters"
    return cleaned, None


def _validate_language(body: dict[str, Any]) -> tuple[str | None, str | None]:
    if "language" not in body or body["language"] is None:
        return "en", None
    raw = body["language"]
    err = _validate_utf8_str(raw, "Language")
    if err is not None:
        return None, err
    cleaned = raw.strip().lower()
    if not cleaned:
        return "en", None
    if cleaned not in config.FORUM_LANGUAGES:
        allowed = ", ".join(config.FORUM_LANGUAGES)
        return None, f"Invalid language '{cleaned}'. Expected one of: {allowed}"
    return cleaned, None


def _validate_crop_tag(body: dict[str, Any]) -> tuple[str | None, str | None]:
    if "cropTag" not in body or body["cropTag"] is None:
        return "General", None
    raw = body["cropTag"]
    err = _validate_utf8_str(raw, "Crop tag")
    if err is not None:
        return None, err
    cleaned = raw.strip() or "General"
    if len(cleaned) > MAX_CROP_TAG_LEN:
        return None, f"Crop tag must be at most {MAX_CROP_TAG_LEN} characters"
    return cleaned, None


def _resolve_author(
    body: dict[str, Any],
    user: dict[str, str] | None,
) -> tuple[tuple[str, str] | None, str | None]:
    if "authorName" in body and body["authorName"] is not None:
        err = _validate_utf8_str(body["authorName"], "authorName")
        if err is not None:
            return None, err
    if "authorRole" in body and body["authorRole"] is not None:
        err = _validate_utf8_str(body["authorRole"], "authorRole")
        if err is not None:
            return None, err

    if user is not None:
        return (user["name"], user["role"]), None

    raw_name = body.get("authorName")
    if raw_name is None:
        author_name = "Guest Farmer"
    else:
        author_name = raw_name.strip() or "Guest Farmer"
        if len(author_name) > MAX_AUTHOR_NAME_LEN:
            return None, f"authorName must be at most {MAX_AUTHOR_NAME_LEN} characters"

    raw_role = body.get("authorRole")
    if raw_role is None:
        author_role = "farmer"
    else:
        author_role = raw_role.strip().lower() or "farmer"
        if author_role == "admin":
            return None, "Admin role requires signing in as an admin user"
        if author_role not in GUEST_ALLOWED_ROLES:
            allowed = ", ".join(GUEST_ALLOWED_ROLES)
            return None, f"Invalid authorRole '{author_role}'. Expected one of: {allowed}"

    return (author_name, author_role), None


def _get_channels() -> tuple[int, dict[str, Any]]:
    counts: dict[str, int] = {}
    with db.DB_LOCKS["forum"]:
        with contextlib.closing(db.get_db_connection("forum")) as conn:
            rows = conn.execute(
                "SELECT channel_id, COUNT(*) AS cnt FROM posts GROUP BY channel_id"
            ).fetchall()
            for row in rows:
                counts[row["channel_id"]] = int(row["cnt"])

    channels = [
        {
            "id": ch["id"],
            "name": ch["name"],
            "type": ch["type"],
            "postCount": counts.get(ch["id"], 0),
        }
        for ch in config.FORUM_CHANNELS
    ]
    return 200, {"channels": channels}


def _get_posts(query: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    raw_channel = (query.get("channel") or ["pan-india"])[0]
    err = _validate_utf8_str(raw_channel, "channel")
    if err is not None:
        return 400, {"error": err}
    channel = raw_channel.strip()
    if not channel:
        channel = "pan-india"
    if channel != "all" and channel not in config.FORUM_CHANNEL_MAP:
        return 400, {"error": f"Invalid forum channel '{channel}'"}

    raw_role = (query.get("role") or [""])[0]
    err = _validate_utf8_str(raw_role, "role")
    if err is not None:
        return 400, {"error": err}
    role = raw_role.strip().lower()
    if role and role != "all" and role not in config.FORUM_ROLES:
        return 400, {"error": f"Invalid role filter '{role}'"}

    raw_language = (query.get("language") or [""])[0]
    err = _validate_utf8_str(raw_language, "language")
    if err is not None:
        return 400, {"error": err}
    language = raw_language.strip().lower()
    if language and language != "all" and language not in config.FORUM_LANGUAGES:
        return 400, {"error": f"Invalid language filter '{language}'"}

    raw_q = (query.get("q") or [""])[0]
    err = _validate_utf8_str(raw_q, "q")
    if err is not None:
        return 400, {"error": err}
    q = raw_q.strip()
    q_cf = q.casefold()

    with db.DB_LOCKS["forum"]:
        with contextlib.closing(db.get_db_connection("forum")) as conn:
            if channel == "all":
                post_rows = conn.execute(
                    "SELECT * FROM posts ORDER BY created_at DESC, id ASC"
                ).fetchall()
                reply_rows = conn.execute(
                    "SELECT * FROM replies ORDER BY created_at ASC, id ASC"
                ).fetchall()
            else:
                post_rows = conn.execute(
                    "SELECT * FROM posts WHERE channel_id = ? ORDER BY created_at DESC, id ASC",
                    (channel,),
                ).fetchall()
                reply_rows = conn.execute(
                    """
                    SELECT r.*
                    FROM replies r
                    INNER JOIN posts p ON p.id = r.post_id
                    WHERE p.channel_id = ?
                    ORDER BY r.created_at ASC, r.id ASC
                    """,
                    (channel,),
                ).fetchall()

    replies_by_post: dict[str, list[dict[str, Any]]] = {}
    for r_row in reply_rows:
        serialized_reply = _serialize_reply(r_row)
        replies_by_post.setdefault(r_row["post_id"], []).append(serialized_reply)

    posts: list[dict[str, Any]] = []
    for p_row in post_rows:
        if role and role != "all" and p_row["author_role"] != role:
            continue
        if language and language != "all" and p_row["language"] != language:
            continue

        post_replies = replies_by_post.get(p_row["id"], [])
        if q_cf:
            matched = (
                q_cf in p_row["title"].casefold()
                or q_cf in p_row["body"].casefold()
                or q_cf in p_row["crop_tag"].casefold()
                or q_cf in p_row["author_name"].casefold()
                or any(
                    q_cf in rep["body"].casefold() or q_cf in rep["authorName"].casefold()
                    for rep in post_replies
                )
            )
            if not matched:
                continue

        posts.append(_serialize_post(p_row, post_replies))

    return 200, {"channel": channel, "posts": posts}


def _get_single_post(raw_post_id: str) -> tuple[int, dict[str, Any]] | None:
    post_id = urllib.parse.unquote(raw_post_id).strip()
    if not post_id or _validate_utf8_str(post_id, "postId") is not None:
        return 404, {"error": "Post not found"}

    with db.DB_LOCKS["forum"]:
        with contextlib.closing(db.get_db_connection("forum")) as conn:
            post_row = conn.execute(
                "SELECT * FROM posts WHERE id = ?",
                (post_id,),
            ).fetchone()
            if post_row is None:
                return 404, {"error": "Post not found"}
            reply_rows = conn.execute(
                "SELECT * FROM replies WHERE post_id = ? ORDER BY created_at ASC, id ASC",
                (post_id,),
            ).fetchall()

    replies = [_serialize_reply(r_row) for r_row in reply_rows]
    return 200, {"post": _serialize_post(post_row, replies)}


def _create_post(body: dict[str, Any], user: dict[str, str] | None) -> tuple[int, dict[str, Any]]:
    raw_channel = body.get("channelId")
    err = _validate_utf8_str(raw_channel, "channelId")
    if err is not None:
        return 400, {"error": err if isinstance(raw_channel, str) else "channelId must be a valid forum channel string"}
    channel_id = raw_channel.strip()
    if channel_id not in config.FORUM_CHANNEL_MAP:
        return 400, {"error": f"Invalid channelId '{channel_id}'"}

    title, err = _validate_required_str(body, "title", MAX_TITLE_LEN, "title")
    if err or title is None:
        return 400, {"error": err or "Invalid title"}

    post_body, err = _validate_required_str(body, "body", MAX_BODY_LEN, "body")
    if err or post_body is None:
        return 400, {"error": err or "Invalid body"}

    language, err = _validate_language(body)
    if err or language is None:
        return 400, {"error": err or "Invalid language"}

    crop_tag, err = _validate_crop_tag(body)
    if err or crop_tag is None:
        return 400, {"error": err or "Invalid cropTag"}

    author, err = _resolve_author(body, user)
    if err or author is None:
        return 400, {"error": err or "Invalid author details"}
    author_name, author_role = author

    post_id = f"EW-FP-{secrets.token_hex(5).upper()}"
    created_at = db.utc_now_iso()

    with db.DB_LOCKS["forum"]:
        with db.db_transaction("forum") as conn:
            conn.execute(
                """
                INSERT INTO posts (
                    id, channel_id, title, body, language, crop_tag,
                    author_name, author_role, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    post_id,
                    channel_id,
                    title,
                    post_body,
                    language,
                    crop_tag,
                    author_name,
                    author_role,
                    created_at,
                ),
            )
        db.sync_json_mirror("forum")

    return 201, {
        "post": {
            "id": post_id,
            "channelId": channel_id,
            "title": title,
            "body": post_body,
            "language": language,
            "cropTag": crop_tag,
            "authorName": author_name,
            "authorRole": author_role,
            "createdAt": created_at,
            "replies": [],
        }
    }


def _create_reply(
    raw_post_id: str,
    body: dict[str, Any],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]]:
    post_id = urllib.parse.unquote(raw_post_id).strip()
    if not post_id or _validate_utf8_str(post_id, "postId") is not None:
        return 404, {"error": "Post not found"}

    with db.DB_LOCKS["forum"]:
        with contextlib.closing(db.get_db_connection("forum")) as conn:
            existing = conn.execute(
                "SELECT id FROM posts WHERE id = ?",
                (post_id,),
            ).fetchone()
            if existing is None:
                return 404, {"error": "Post not found"}

    reply_body, err = _validate_required_str(body, "body", MAX_BODY_LEN, "body")
    if err or reply_body is None:
        return 400, {"error": err or "Invalid reply body"}

    language, err = _validate_language(body)
    if err or language is None:
        return 400, {"error": err or "Invalid language"}

    author, err = _resolve_author(body, user)
    if err or author is None:
        return 400, {"error": err or "Invalid author details"}
    author_name, author_role = author

    reply_id = f"EW-FR-{secrets.token_hex(5).upper()}"
    created_at = db.utc_now_iso()

    with db.DB_LOCKS["forum"]:
        with db.db_transaction("forum") as conn:
            still_exists = conn.execute(
                "SELECT id FROM posts WHERE id = ?",
                (post_id,),
            ).fetchone()
            if still_exists is None:
                return 404, {"error": "Post not found"}
            conn.execute(
                """
                INSERT INTO replies (
                    id, post_id, body, language, author_name, author_role, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reply_id,
                    post_id,
                    reply_body,
                    language,
                    author_name,
                    author_role,
                    created_at,
                ),
            )
        db.sync_json_mirror("forum")

    return 201, {
        "reply": {
            "id": reply_id,
            "postId": post_id,
            "body": reply_body,
            "language": language,
            "authorName": author_name,
            "authorRole": author_role,
            "createdAt": created_at,
        }
    }


def handle_get(
    handler: Any,
    path: str,
    query: dict[str, list[str]],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle GET /api/forum* requests."""
    if path == "/api/forum/channels":
        return _get_channels()
    if path == "/api/forum/posts":
        return _get_posts(query)
    single_match = _SINGLE_POST_RE.match(path)
    if single_match:
        return _get_single_post(single_match.group(1))
    return None


def handle_post(
    handler: Any,
    path: str,
    body: dict[str, Any],
    user: dict[str, str] | None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle POST /api/forum* requests."""
    if path == "/api/forum/posts":
        return _create_post(body, user)
    reply_match = _POST_REPLIES_RE.match(path)
    if reply_match:
        return _create_reply(reply_match.group(1), body, user)
    return None
