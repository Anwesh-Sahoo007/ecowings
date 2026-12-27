"""Isolated SQLite database layer with DELETE journal mode and atomic UTF-8 JSON mirrors."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.config import get_data_dir

VALID_DBS: tuple[str, ...] = ("bookings", "soil_analytics", "forum")

DB_LOCKS: dict[str, threading.RLock] = {name: threading.RLock() for name in VALID_DBS}

BOOKINGS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS bookings (
    id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL,
    district TEXT NOT NULL,
    village TEXT NOT NULL,
    pincode TEXT NOT NULL,
    coordinates TEXT NOT NULL DEFAULT '',
    land_area_acres REAL NOT NULL,
    service_type TEXT NOT NULL,
    preferred_date TEXT NOT NULL,
    target_crop TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pending',
    crm_notes TEXT NOT NULL DEFAULT '',
    submitted_by_user_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bookings_status ON bookings(status);
CREATE INDEX IF NOT EXISTS idx_bookings_created_at ON bookings(created_at DESC);

CREATE TABLE IF NOT EXISTS inquiries (
    id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    organization TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    inquiry_type TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL,
    message TEXT NOT NULL,
    preferred_contact TEXT NOT NULL DEFAULT 'email',
    status TEXT NOT NULL DEFAULT 'New',
    crm_notes TEXT NOT NULL DEFAULT '',
    submitted_by_user_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inquiries_type ON inquiries(inquiry_type);
CREATE INDEX IF NOT EXISTS idx_inquiries_status ON inquiries(status);
CREATE INDEX IF NOT EXISTS idx_inquiries_created_at ON inquiries(created_at DESC);
"""

SOIL_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS soil_records (
    id TEXT PRIMARY KEY,
    farmer_name TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL,
    sensor_source TEXT NOT NULL DEFAULT 'manual',
    soil_type TEXT NOT NULL,
    area REAL NOT NULL,
    area_unit TEXT NOT NULL DEFAULT 'acre',
    area_acres REAL NOT NULL,
    target_crop TEXT NOT NULL,
    nitrogen REAL NOT NULL,
    phosphorus REAL NOT NULL,
    potassium REAL NOT NULL,
    ph REAL NOT NULL,
    ec REAL NOT NULL,
    moisture REAL NOT NULL,
    humidity REAL NOT NULL,
    temperature REAL NOT NULL,
    safe_limits_json TEXT NOT NULL,
    recommendations_json TEXT NOT NULL,
    chemical_saved_kg REAL NOT NULL DEFAULT 0.0,
    reduction_percent REAL NOT NULL DEFAULT 0.0,
    submitted_by_user_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_soil_records_created_at ON soil_records(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_soil_records_crop ON soil_records(target_crop);
"""

FORUM_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS posts (
    id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    crop_tag TEXT NOT NULL DEFAULT 'General',
    author_name TEXT NOT NULL,
    author_role TEXT NOT NULL DEFAULT 'farmer',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_posts_channel ON posts(channel_id);
CREATE INDEX IF NOT EXISTS idx_posts_created_at ON posts(created_at DESC);

CREATE TABLE IF NOT EXISTS replies (
    id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL,
    body TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    author_name TEXT NOT NULL,
    author_role TEXT NOT NULL DEFAULT 'farmer',
    created_at TEXT NOT NULL,
    FOREIGN KEY (post_id) REFERENCES posts(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_replies_post_id ON replies(post_id);
"""

SEED_FORUM_POSTS: tuple[dict[str, str], ...] = (
    {
        "id": "EW-FP-SEED-001",
        "channel_id": "pan-india",
        "title": "How to reduce excess Urea usage in Wheat without losing yield?",
        "body": (
            "Many farmers in our cluster apply 2-3 extra bags of Urea per acre out of habit. "
            "With ICAR Soil Health Card testing and Nano Urea foliar drone spraying, we cut chemical "
            "nitrogen by 28% while maintaining 21 quintals/acre. Share your field experiences!"
        ),
        "language": "en",
        "crop_tag": "Wheat",
        "author_name": "Dr. Anand Patel",
        "author_role": "expert",
        "created_at": "2026-12-01T08:30:00Z",
    },
    {
        "id": "EW-FP-SEED-002",
        "channel_id": "uttar-pradesh",
        "title": "गेहूँ में संतुलित NPK और नैनो यूरिया ड्रोन छिड़काव का सही समय क्या है?",
        "body": (
            "मेरे 3 एकड़ खेत (दोमट मिट्टी, बाराबंकी) में नाइट्रोजन कम और फॉस्फोरस मध्यम है। "
            "बुवाई के बाद पहली सिंचाई पर यूरिया की मात्रा कितनी कम की जा सकती है और क्या ड्रोन छिड़काव लाभकारी रहेगा?"
        ),
        "language": "hi",
        "crop_tag": "Wheat",
        "author_name": "Ramesh Kumar",
        "author_role": "farmer",
        "created_at": "2026-12-02T09:15:00Z",
    },
    {
        "id": "EW-FP-SEED-003",
        "channel_id": "punjab",
        "title": "Managing Soil EC and Paddy Stubble Moisture Before Rabi Sowing",
        "body": (
            "Our recent soil tests in Ludhiana showed slightly elevated EC (1.1 dS/m) and low zinc. "
            "Using happy seeder mulching and targeted gypsum/zinc sulphate application helped stabilize pH."
        ),
        "language": "en",
        "crop_tag": "Rice",
        "author_name": "Harpreet Singh",
        "author_role": "mentor",
        "created_at": "2026-12-03T10:00:00Z",
    },
    {
        "id": "EW-FP-SEED-004",
        "channel_id": "maharashtra",
        "title": "कपास और सोयाबीन में पीला मोज़ेक व कीट नियंत्रण के लिए प्रिसिजन ड्रोन छिड़काव",
        "body": (
            "विदर्भ क्षेत्र में मजदूरों की कमी के कारण समय पर छिड़काव नहीं हो पाता था। "
            "ईकोविंग्स ड्रोन सेवा से प्रति एकड़ पानी और रसायन दोनों की बचत हुई और पत्तियों पर एकसमान छिड़काव हुआ।"
        ),
        "language": "hi",
        "crop_tag": "Cotton",
        "author_name": "Meena Devi",
        "author_role": "mentor",
        "created_at": "2026-12-04T11:20:00Z",
    },
    {
        "id": "EW-FP-SEED-005",
        "channel_id": "gujarat",
        "title": "Improving Black Cotton Soil Drainage & Potassium Balance in Groundnut",
        "body": (
            "In Saurashtra black cotton soils, excess basal DAP often locks up micronutrients. "
            "Checking soil pH and potassium before top-dressing saves cost and improves pod filling."
        ),
        "language": "en",
        "crop_tag": "Groundnut",
        "author_name": "Dr. Anand Patel",
        "author_role": "expert",
        "created_at": "2026-12-05T07:45:00Z",
    },
    {
        "id": "EW-FP-SEED-006",
        "channel_id": "tamil-nadu",
        "title": "Precise Moisture & EC Monitoring for Sugarcane Drip Fertigation",
        "body": (
            "Combining soil moisture sensors with weekly EC checks prevents salt buildup near the root zone "
            "and reduces MOP wastage across red sandy loam plots."
        ),
        "language": "en",
        "crop_tag": "Sugarcane",
        "author_name": "Karthik Subramanian",
        "author_role": "farmer",
        "created_at": "2026-12-06T06:50:00Z",
    },
)

SEED_FORUM_REPLIES: tuple[dict[str, str], ...] = (
    {
        "id": "EW-FR-SEED-001",
        "post_id": "EW-FP-SEED-001",
        "body": "Verified in our Barabanki FPO — testing soil first cut our basal DAP and urea spend by almost Rs 1,800 per acre.",
        "language": "en",
        "author_name": "Ramesh Kumar",
        "author_role": "farmer",
        "created_at": "2026-12-01T10:15:00Z",
    },
    {
        "id": "EW-FR-SEED-002",
        "post_id": "EW-FP-SEED-002",
        "body": (
            "रमेश जी, 21–25 दिन (CRI अवस्था) पर पहली सिंचाई के बाद मृदा स्वास्थ्य कार्ड की सिफारिश के अनुसार ही "
            "आधी टॉप-ड्रेसिंग यूरिया दें और 35–40 दिन पर नैनो यूरिया ड्रोन छिड़काव करें। इससे 25–30% यूरिया की बचत होगी।"
        ),
        "language": "hi",
        "author_name": "Dr. Anand Patel",
        "author_role": "expert",
        "created_at": "2026-12-02T11:30:00Z",
    },
    {
        "id": "EW-FR-SEED-003",
        "post_id": "EW-FP-SEED-003",
        "body": "Adding 10 kg/acre Zinc Sulphate only when soil DTPA-Zn is deficient prevents unnecessary salt load.",
        "language": "en",
        "author_name": "Dr. Anand Patel",
        "author_role": "expert",
        "created_at": "2026-12-03T12:10:00Z",
    },
    {
        "id": "EW-FR-SEED-004",
        "post_id": "EW-FP-SEED-004",
        "body": (
            "मीना जी, सुबह 6 से 9 बजे के बीच कम हवा में ड्रोन छिड़काव कराने से पत्तियों पर दवा बेहतर चिपकती है "
            "और किसान रसायन के सीधे संपर्क से भी सुरक्षित रहते हैं।"
        ),
        "language": "hi",
        "author_name": "Ramesh Kumar",
        "author_role": "farmer",
        "created_at": "2026-12-04T14:05:00Z",
    },
    {
        "id": "EW-FR-SEED-005",
        "post_id": "EW-FP-SEED-005",
        "body": "We also added gypsum at flowering stage as recommended on the Soil Health Dashboard — pod quality improved noticeably.",
        "language": "en",
        "author_name": "Meena Devi",
        "author_role": "mentor",
        "created_at": "2026-12-05T13:25:00Z",
    },
    {
        "id": "EW-FR-SEED-006",
        "post_id": "EW-FP-SEED-006",
        "body": "Great practice — keeping moisture in the 45-70% agronomic zone avoids nutrient leaching below the root zone.",
        "language": "en",
        "author_name": "Priya Sharma (EcoWings CRM)",
        "author_role": "admin",
        "created_at": "2026-12-06T09:40:00Z",
    },
)


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_db_name(name: str) -> str:
    if name not in VALID_DBS:
        raise ValueError(f"Unknown EcoWings database '{name}'. Expected one of {VALID_DBS}.")
    return name


def get_db_path(name: str) -> Path:
    """Return SQLite database file path for the given logical database."""
    _validate_db_name(name)
    return get_data_dir() / f"{name}.db"


def get_json_path(name: str) -> Path:
    """Return human-readable UTF-8 JSON mirror path for the given logical database."""
    _validate_db_name(name)
    return get_data_dir() / f"{name}.json"


def get_db_connection(name: str) -> sqlite3.Connection:
    """Open a configured SQLite connection in DELETE journal mode for the given database."""
    _validate_db_name(name)
    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = get_db_path(name)
    conn = sqlite3.connect(str(db_path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextlib.contextmanager
def db_transaction(name: str) -> Iterator[sqlite3.Connection]:
    """Thread-safe SQLite transaction context manager using per-DB RLock."""
    _validate_db_name(name)
    lock = DB_LOCKS[name]
    with lock:
        conn = get_db_connection(name)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _atomic_write_json(target_path: Path, name: str, payload: dict[str, Any]) -> Path:
    data_dir = target_path.parent
    data_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = data_dir / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp_path, target_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return target_path


def sync_json_mirror(name: str) -> Path:
    """Serialize the full database state to an atomic, pretty-printed UTF-8 JSON mirror."""
    _validate_db_name(name)
    lock = DB_LOCKS[name]
    with lock:
        with contextlib.closing(get_db_connection(name)) as conn:
            if name == "bookings":
                rows = conn.execute(
                    "SELECT * FROM bookings ORDER BY created_at DESC, id ASC"
                ).fetchall()
                items = [dict(row) for row in rows]
                payload: dict[str, Any] = {
                    "database": "bookings",
                    "updatedAt": utc_now_iso(),
                    "count": len(items),
                    "bookings": items,
                }
                inquiry_rows = conn.execute(
                    "SELECT * FROM inquiries ORDER BY created_at DESC, id ASC"
                ).fetchall()
                inquiry_items = [dict(row) for row in inquiry_rows]
                inquiry_payload: dict[str, Any] = {
                    "database": "inquiries",
                    "updatedAt": utc_now_iso(),
                    "count": len(inquiry_items),
                    "inquiries": inquiry_items,
                }
                _atomic_write_json(get_data_dir() / "inquiries.json", "inquiries", inquiry_payload)
            elif name == "soil_analytics":
                rows = conn.execute(
                    "SELECT * FROM soil_records ORDER BY created_at DESC, id ASC"
                ).fetchall()
                records: list[dict[str, Any]] = []
                for row in rows:
                    item = dict(row)
                    safe_limits_raw = item.pop("safe_limits_json", "[]")
                    recs_raw = item.pop("recommendations_json", "{}")
                    try:
                        item["safe_limits"] = json.loads(safe_limits_raw)
                    except json.JSONDecodeError:
                        item["safe_limits"] = []
                    try:
                        item["recommendations"] = json.loads(recs_raw)
                    except json.JSONDecodeError:
                        item["recommendations"] = {}
                    records.append(item)
                payload = {
                    "database": "soil_analytics",
                    "updatedAt": utc_now_iso(),
                    "count": len(records),
                    "records": records,
                }
            else:  # forum
                post_rows = conn.execute(
                    "SELECT * FROM posts ORDER BY created_at DESC, id ASC"
                ).fetchall()
                reply_rows = conn.execute(
                    "SELECT * FROM replies ORDER BY created_at ASC, id ASC"
                ).fetchall()
                replies_by_post: dict[str, list[dict[str, Any]]] = {}
                for r in reply_rows:
                    r_dict = dict(r)
                    replies_by_post.setdefault(r_dict["post_id"], []).append(r_dict)
                posts_with_replies: list[dict[str, Any]] = []
                for p in post_rows:
                    p_dict = dict(p)
                    p_dict["replies"] = replies_by_post.get(p_dict["id"], [])
                    posts_with_replies.append(p_dict)
                payload = {
                    "database": "forum",
                    "updatedAt": utc_now_iso(),
                    "postCount": len(posts_with_replies),
                    "replyCount": len(reply_rows),
                    "posts": posts_with_replies,
                }
        return _atomic_write_json(get_json_path(name), name, payload)


def init_all_dbs() -> None:
    """Create tables/indexes for all 3 isolated databases and sync clean JSON mirrors."""
    schemas = {
        "bookings": BOOKINGS_SCHEMA_SQL,
        "soil_analytics": SOIL_SCHEMA_SQL,
        "forum": FORUM_SCHEMA_SQL,
    }
    for db_name, schema_sql in schemas.items():
        with db_transaction(db_name) as conn:
            conn.executescript(schema_sql)
        sync_json_mirror(db_name)


def seed_all_dbs() -> None:
    """Idempotently seed bilingual forum threads while leaving bookings and soil DBs clean."""
    with db_transaction("forum") as conn:
        for post in SEED_FORUM_POSTS:
            conn.execute(
                """
                INSERT OR IGNORE INTO posts (
                    id, channel_id, title, body, language, crop_tag,
                    author_name, author_role, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    post["id"],
                    post["channel_id"],
                    post["title"],
                    post["body"],
                    post["language"],
                    post["crop_tag"],
                    post["author_name"],
                    post["author_role"],
                    post["created_at"],
                ),
            )
        for reply in SEED_FORUM_REPLIES:
            conn.execute(
                """
                INSERT OR IGNORE INTO replies (
                    id, post_id, body, language, author_name, author_role, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reply["id"],
                    reply["post_id"],
                    reply["body"],
                    reply["language"],
                    reply["author_name"],
                    reply["author_role"],
                    reply["created_at"],
                ),
            )
    sync_json_mirror("forum")
