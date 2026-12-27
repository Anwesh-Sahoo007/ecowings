"""Runtime configuration, forum channels, preset accounts, and domain constants."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
HOST = "127.0.0.1"
MAX_JSON_BODY_BYTES = 1_048_576  # 1 MiB
SESSION_COOKIE_NAME = "ecowings_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600


def get_port() -> int:
    """Resolve HTTP server port dynamically from ECOWINGS_PORT."""
    raw = os.environ.get("ECOWINGS_PORT", "8000").strip()
    return int(raw) if raw else 8000


def get_data_dir() -> Path:
    """Resolve database directory dynamically from ECOWINGS_DATA_DIR."""
    raw = os.environ.get("ECOWINGS_DATA_DIR", "").strip()
    if raw:
        return Path(raw)
    if os.environ.get("VERCEL"):
        return Path("/tmp/ecowings_data")
    return BASE_DIR / "data"


def get_sensor_url() -> str:
    """Resolve optional remote soil sensor URL dynamically."""
    return os.environ.get("ECOWINGS_SENSOR_URL", "").strip()


# 37 Forum Channels: 1 National (Pan-India) + 28 States + 8 Union Territories
FORUM_CHANNELS: tuple[dict[str, str], ...] = (
    # National (1)
    {"id": "pan-india", "name": "Pan-India", "type": "national"},
    # States (28)
    {"id": "andhra-pradesh", "name": "Andhra Pradesh", "type": "state"},
    {"id": "arunachal-pradesh", "name": "Arunachal Pradesh", "type": "state"},
    {"id": "assam", "name": "Assam", "type": "state"},
    {"id": "bihar", "name": "Bihar", "type": "state"},
    {"id": "chhattisgarh", "name": "Chhattisgarh", "type": "state"},
    {"id": "goa", "name": "Goa", "type": "state"},
    {"id": "gujarat", "name": "Gujarat", "type": "state"},
    {"id": "haryana", "name": "Haryana", "type": "state"},
    {"id": "himachal-pradesh", "name": "Himachal Pradesh", "type": "state"},
    {"id": "jharkhand", "name": "Jharkhand", "type": "state"},
    {"id": "karnataka", "name": "Karnataka", "type": "state"},
    {"id": "kerala", "name": "Kerala", "type": "state"},
    {"id": "madhya-pradesh", "name": "Madhya Pradesh", "type": "state"},
    {"id": "maharashtra", "name": "Maharashtra", "type": "state"},
    {"id": "manipur", "name": "Manipur", "type": "state"},
    {"id": "meghalaya", "name": "Meghalaya", "type": "state"},
    {"id": "mizoram", "name": "Mizoram", "type": "state"},
    {"id": "nagaland", "name": "Nagaland", "type": "state"},
    {"id": "odisha", "name": "Odisha", "type": "state"},
    {"id": "punjab", "name": "Punjab", "type": "state"},
    {"id": "rajasthan", "name": "Rajasthan", "type": "state"},
    {"id": "sikkim", "name": "Sikkim", "type": "state"},
    {"id": "tamil-nadu", "name": "Tamil Nadu", "type": "state"},
    {"id": "telangana", "name": "Telangana", "type": "state"},
    {"id": "tripura", "name": "Tripura", "type": "state"},
    {"id": "uttar-pradesh", "name": "Uttar Pradesh", "type": "state"},
    {"id": "uttarakhand", "name": "Uttarakhand", "type": "state"},
    {"id": "west-bengal", "name": "West Bengal", "type": "state"},
    # Union Territories (8)
    {"id": "andaman-and-nicobar-islands", "name": "Andaman and Nicobar Islands", "type": "ut"},
    {"id": "chandigarh", "name": "Chandigarh", "type": "ut"},
    {
        "id": "dadra-and-nagar-haveli-and-daman-and-diu",
        "name": "Dadra and Nagar Haveli and Daman and Diu",
        "type": "ut",
    },
    {"id": "delhi", "name": "Delhi", "type": "ut"},
    {"id": "jammu-and-kashmir", "name": "Jammu and Kashmir", "type": "ut"},
    {"id": "ladakh", "name": "Ladakh", "type": "ut"},
    {"id": "lakshadweep", "name": "Lakshadweep", "type": "ut"},
    {"id": "puducherry", "name": "Puducherry", "type": "ut"},
)

FORUM_CHANNEL_MAP: dict[str, dict[str, str]] = {
    channel["id"]: channel for channel in FORUM_CHANNELS
}

PRESET_USERS: tuple[dict[str, str], ...] = (
    {
        "id": "usr-farmer-1",
        "email": "ramesh.farmer@ecowings.in",
        "password": "Farmer@123",
        "role": "farmer",
        "name": "Ramesh Kumar",
        "state": "Uttar Pradesh",
    },
    {
        "id": "usr-admin-1",
        "email": "admin.crm@ecowings.in",
        "password": "Admin@123",
        "role": "admin",
        "name": "Priya Sharma (EcoWings CRM)",
        "state": "Delhi",
    },
    {
        "id": "usr-expert-1",
        "email": "dr.patel@ecowings.in",
        "password": "Expert@123",
        "role": "expert",
        "name": "Dr. Anand Patel",
        "state": "Gujarat",
    },
    {
        "id": "usr-mentor-1",
        "email": "meena.mentor@ecowings.in",
        "password": "Mentor@123",
        "role": "mentor",
        "name": "Meena Devi",
        "state": "Maharashtra",
    },
)

SERVICE_TYPES: dict[str, str] = {
    "soil_testing": "Soil Testing & ICAR Analytics",
    "drone_spraying": "Precision Drone Spraying",
    "machinery_spraying": "Precision Machinery Spraying",
    "combo_soil_and_spray": "Soil Testing + Precision Spraying Combo",
}

BOOKING_STATUSES: tuple[str, ...] = (
    "Pending",
    "Contacted",
    "Confirmed",
    "Scheduled",
    "Completed",
    "Cancelled",
)

FORUM_LANGUAGES: tuple[str, ...] = ("en", "hi", "bilingual")

FORUM_ROLES: tuple[str, ...] = ("farmer", "expert", "mentor", "admin", "stakeholder")

INQUIRY_TYPES: dict[str, str] = {
    "customer": "Customer / Farm Service Inquiry",
    "investor": "Investor Relations & Pitch Deck",
    "partner": "Strategic Partnership (FPO / KVK / OEM)",
    "media": "Media & General Inquiry",
}

INQUIRY_STATUSES: tuple[str, ...] = (
    "New",
    "In Review",
    "Contacted",
    "Scheduled",
    "Archived",
)
