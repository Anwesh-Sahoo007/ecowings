"""Deterministic Indian agronomy engine: ICAR SHC limits, fertilizer math, and sensor fallback."""

from __future__ import annotations

import copy
import json
import math
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from backend.config import get_sensor_url

ACRE_TO_HECTARE = 0.404686
SENSOR_TIMEOUT_SECONDS = 1.5
MAX_REMOTE_SENSOR_BYTES = 65_536
MAX_AREA = 1_000_000.0
MAX_NITROGEN = 10_000.0
MAX_PHOSPHORUS = 5_000.0
MAX_POTASSIUM = 10_000.0
MAX_EC = 100.0

STBR_FACTORS: dict[str, float] = {
    "Low": 1.25,
    "Optimal": 1.00,
    "High": 0.0,
}

# Excessive farmer blanket practice multipliers over SAU/ICAR target doses
BLANKET_MULTIPLIERS: dict[str, float] = {
    "nitrogen": 1.50,
    "phosphorus": 1.45,
    "potassium": 1.40,
}

SOIL_TYPES: tuple[dict[str, Any], ...] = (
    {
        "id": "alluvial",
        "name": "Alluvial",
        "hindiName": "जलोढ़ मिट्टी",
        "region": "Indo-Gangetic Plains (Punjab, Haryana, UP, Bihar, West Bengal)",
        "description": "Fertile riverine loam rich in potash and lime; well suited for cereals, pulses, and sugarcane.",
        "affinityCrops": ["Wheat", "Rice / Paddy", "Sugarcane", "Maize", "Mustard"],
        "defaultReading": {
            "nitrogen": 255.0,
            "phosphorus": 18.0,
            "potassium": 195.0,
            "ph": 7.1,
            "ec": 0.48,
            "moisture": 46.0,
            "humidity": 58.0,
            "temperature": 25.5,
        },
    },
    {
        "id": "black-regur",
        "name": "Black (Regur)",
        "hindiName": "काली (रेगुर) मिट्टी",
        "region": "Deccan Plateau (Maharashtra, Madhya Pradesh, Gujarat, Telangana)",
        "description": "Deep moisture-retentive Vertisol clay-loam rich in calcium and potassium, typically alkaline.",
        "affinityCrops": ["Cotton", "Soybean", "Chickpea (Chana)", "Wheat", "Sugarcane"],
        "defaultReading": {
            "nitrogen": 215.0,
            "phosphorus": 14.0,
            "potassium": 305.0,
            "ph": 7.9,
            "ec": 0.68,
            "moisture": 52.0,
            "humidity": 50.0,
            "temperature": 28.5,
        },
    },
    {
        "id": "red",
        "name": "Red",
        "hindiName": "लाल मिट्टी",
        "region": "Southern & Eastern Peninsula (Tamil Nadu, Karnataka, Odisha, Jharkhand)",
        "description": "Porous iron-rich Alfisol with mild acidity and moderate-to-low nitrogen and phosphorus.",
        "affinityCrops": ["Groundnut", "Maize", "Tomato", "Cotton", "Chickpea (Chana)"],
        "defaultReading": {
            "nitrogen": 190.0,
            "phosphorus": 9.0,
            "potassium": 145.0,
            "ph": 6.1,
            "ec": 0.36,
            "moisture": 38.0,
            "humidity": 60.0,
            "temperature": 28.0,
        },
    },
    {
        "id": "laterite",
        "name": "Laterite",
        "hindiName": "लैटेराइट मिट्टी",
        "region": "Western Ghats & Coastal Belts (Kerala, Karnataka, Goa, Konkan, Odisha)",
        "description": "Leached acidic soil formed under heavy monsoon rainfall; benefits from liming and organic matter.",
        "affinityCrops": ["Rice / Paddy", "Groundnut", "Tomato", "Sugarcane", "Maize"],
        "defaultReading": {
            "nitrogen": 175.0,
            "phosphorus": 8.0,
            "potassium": 105.0,
            "ph": 5.4,
            "ec": 0.28,
            "moisture": 54.0,
            "humidity": 74.0,
            "temperature": 27.0,
        },
    },
    {
        "id": "arid-desert",
        "name": "Arid / Desert",
        "hindiName": "मरुस्थलीय मिट्टी",
        "region": "Western Arid Zone (Rajasthan, Kutch, Southern Haryana)",
        "description": "Sandy alkaline soil with low moisture retention, low organic N, and elevated salinity risk.",
        "affinityCrops": ["Mustard", "Chickpea (Chana)", "Groundnut", "Cotton"],
        "defaultReading": {
            "nitrogen": 145.0,
            "phosphorus": 11.0,
            "potassium": 235.0,
            "ph": 8.3,
            "ec": 1.45,
            "moisture": 22.0,
            "humidity": 34.0,
            "temperature": 34.0,
        },
    },
    {
        "id": "forest-mountain",
        "name": "Forest & Mountain",
        "hindiName": "पर्वतीय एवं वन मिट्टी",
        "region": "Himalayan & Hill Regions (Himachal Pradesh, Uttarakhand, J&K, Northeast)",
        "description": "Humus-rich cool hill soil with higher organic nitrogen and mildly acidic pH.",
        "affinityCrops": ["Maize", "Tomato", "Wheat", "Soybean", "Rice / Paddy"],
        "defaultReading": {
            "nitrogen": 340.0,
            "phosphorus": 21.0,
            "potassium": 175.0,
            "ph": 5.8,
            "ec": 0.25,
            "moisture": 56.0,
            "humidity": 66.0,
            "temperature": 17.5,
        },
    },
)

CROPS: tuple[dict[str, Any], ...] = (
    {
        "id": "wheat",
        "name": "Wheat",
        "hindiName": "गेहूँ",
        "season": "Rabi",
        "targetN": 120.0,
        "targetP2O5": 60.0,
        "targetK2O": 40.0,
        "phMin": 6.0,
        "phMax": 7.8,
        "ecMax": 2.0,
        "moistureMin": 30.0,
        "moistureMax": 65.0,
        "tempMin": 12.0,
        "tempMax": 28.0,
        "preferredSoils": ["Alluvial", "Black (Regur)", "Forest & Mountain"],
    },
    {
        "id": "rice-paddy",
        "name": "Rice / Paddy",
        "hindiName": "धान (चावल)",
        "season": "Kharif",
        "targetN": 120.0,
        "targetP2O5": 60.0,
        "targetK2O": 40.0,
        "phMin": 5.5,
        "phMax": 7.5,
        "ecMax": 2.0,
        "moistureMin": 45.0,
        "moistureMax": 85.0,
        "tempMin": 20.0,
        "tempMax": 35.0,
        "preferredSoils": ["Alluvial", "Laterite", "Forest & Mountain"],
    },
    {
        "id": "maize",
        "name": "Maize",
        "hindiName": "मक्का",
        "season": "Kharif / Rabi",
        "targetN": 120.0,
        "targetP2O5": 60.0,
        "targetK2O": 40.0,
        "phMin": 5.8,
        "phMax": 7.5,
        "ecMax": 1.7,
        "moistureMin": 35.0,
        "moistureMax": 65.0,
        "tempMin": 18.0,
        "tempMax": 32.0,
        "preferredSoils": ["Alluvial", "Red", "Forest & Mountain", "Laterite"],
    },
    {
        "id": "cotton",
        "name": "Cotton",
        "hindiName": "कपास",
        "season": "Kharif",
        "targetN": 100.0,
        "targetP2O5": 50.0,
        "targetK2O": 50.0,
        "phMin": 6.2,
        "phMax": 8.4,
        "ecMax": 3.5,
        "moistureMin": 30.0,
        "moistureMax": 65.0,
        "tempMin": 21.0,
        "tempMax": 36.0,
        "preferredSoils": ["Black (Regur)", "Alluvial", "Red", "Arid / Desert"],
    },
    {
        "id": "sugarcane",
        "name": "Sugarcane",
        "hindiName": "गन्ना",
        "season": "Annual",
        "targetN": 250.0,
        "targetP2O5": 115.0,
        "targetK2O": 115.0,
        "phMin": 6.0,
        "phMax": 8.0,
        "ecMax": 1.8,
        "moistureMin": 40.0,
        "moistureMax": 75.0,
        "tempMin": 20.0,
        "tempMax": 35.0,
        "preferredSoils": ["Alluvial", "Black (Regur)", "Laterite"],
    },
    {
        "id": "chickpea-chana",
        "name": "Chickpea (Chana)",
        "hindiName": "चना",
        "season": "Rabi",
        "targetN": 20.0,
        "targetP2O5": 40.0,
        "targetK2O": 20.0,
        "phMin": 6.0,
        "phMax": 8.2,
        "ecMax": 1.8,
        "moistureMin": 20.0,
        "moistureMax": 55.0,
        "tempMin": 14.0,
        "tempMax": 30.0,
        "preferredSoils": ["Black (Regur)", "Alluvial", "Red", "Arid / Desert"],
    },
    {
        "id": "mustard",
        "name": "Mustard",
        "hindiName": "सरसों",
        "season": "Rabi",
        "targetN": 80.0,
        "targetP2O5": 40.0,
        "targetK2O": 30.0,
        "phMin": 6.0,
        "phMax": 8.3,
        "ecMax": 2.8,
        "moistureMin": 22.0,
        "moistureMax": 55.0,
        "tempMin": 12.0,
        "tempMax": 29.0,
        "preferredSoils": ["Alluvial", "Arid / Desert", "Black (Regur)"],
    },
    {
        "id": "soybean",
        "name": "Soybean",
        "hindiName": "सोयाबीन",
        "season": "Kharif",
        "targetN": 30.0,
        "targetP2O5": 60.0,
        "targetK2O": 40.0,
        "phMin": 6.0,
        "phMax": 7.6,
        "ecMax": 1.5,
        "moistureMin": 35.0,
        "moistureMax": 65.0,
        "tempMin": 20.0,
        "tempMax": 32.0,
        "preferredSoils": ["Black (Regur)", "Alluvial", "Forest & Mountain"],
    },
    {
        "id": "tomato",
        "name": "Tomato",
        "hindiName": "टमाटर",
        "season": "Year-round / Rabi-Kharif",
        "targetN": 120.0,
        "targetP2O5": 60.0,
        "targetK2O": 60.0,
        "phMin": 5.8,
        "phMax": 7.4,
        "ecMax": 1.5,
        "moistureMin": 35.0,
        "moistureMax": 65.0,
        "tempMin": 16.0,
        "tempMax": 30.0,
        "preferredSoils": ["Red", "Alluvial", "Laterite", "Forest & Mountain"],
    },
    {
        "id": "groundnut",
        "name": "Groundnut",
        "hindiName": "मूंगफली",
        "season": "Kharif / Summer",
        "targetN": 25.0,
        "targetP2O5": 50.0,
        "targetK2O": 75.0,
        "phMin": 5.8,
        "phMax": 7.6,
        "ecMax": 1.6,
        "moistureMin": 28.0,
        "moistureMax": 60.0,
        "tempMin": 21.0,
        "tempMax": 34.0,
        "preferredSoils": ["Red", "Alluvial", "Laterite", "Arid / Desert"],
    },
)

SAFE_LIMITS: tuple[dict[str, Any], ...] = (
    {
        "key": "nitrogen",
        "name": "Nitrogen (N)",
        "unit": "kg/ha",
        "category": "ICAR SHC Statutory",
        "source": "ICAR Soil Health Card (SHC)",
        "optimalMin": 280.0,
        "optimalMax": 560.0,
        "displayMin": 0.0,
        "displayMax": 800.0,
        "safeRangeText": "280 - 560 kg/ha (Optimal / Medium)",
        "bands": [
            {"condition": "< 280", "status": "Low", "label": "Low"},
            {"condition": "280 - 560", "status": "Optimal", "label": "Optimal / Medium"},
            {"condition": "> 560", "status": "High", "label": "High"},
        ],
    },
    {
        "key": "phosphorus",
        "name": "Phosphorus (P)",
        "unit": "kg/ha",
        "category": "ICAR SHC Statutory",
        "source": "ICAR Soil Health Card (SHC)",
        "optimalMin": 10.0,
        "optimalMax": 25.0,
        "displayMin": 0.0,
        "displayMax": 60.0,
        "safeRangeText": "10 - 25 kg/ha (Optimal / Medium)",
        "bands": [
            {"condition": "< 10", "status": "Low", "label": "Low"},
            {"condition": "10 - 25", "status": "Optimal", "label": "Optimal / Medium"},
            {"condition": "> 25", "status": "High", "label": "High"},
        ],
    },
    {
        "key": "potassium",
        "name": "Potassium (K)",
        "unit": "kg/ha",
        "category": "ICAR SHC Statutory",
        "source": "ICAR Soil Health Card (SHC)",
        "optimalMin": 120.0,
        "optimalMax": 280.0,
        "displayMin": 0.0,
        "displayMax": 500.0,
        "safeRangeText": "120 - 280 kg/ha (Optimal / Medium)",
        "bands": [
            {"condition": "< 120", "status": "Low", "label": "Low"},
            {"condition": "120 - 280", "status": "Optimal", "label": "Optimal / Medium"},
            {"condition": "> 280", "status": "High", "label": "High"},
        ],
    },
    {
        "key": "ph",
        "name": "Soil pH",
        "unit": "pH",
        "category": "ICAR SHC Statutory",
        "source": "ICAR Soil Health Card (SHC)",
        "optimalMin": 6.5,
        "optimalMax": 7.5,
        "displayMin": 3.5,
        "displayMax": 10.5,
        "safeRangeText": "6.5 - 7.5 pH (Optimal / Neutral)",
        "bands": [
            {"condition": "< 6.5", "status": "Acidic", "label": "Acidic"},
            {"condition": "6.5 - 7.5", "status": "Optimal", "label": "Optimal / Neutral"},
            {"condition": "> 7.5", "status": "Alkaline", "label": "Alkaline"},
        ],
    },
    {
        "key": "ec",
        "name": "Electrical Conductivity (EC)",
        "unit": "dS/m",
        "category": "ICAR SHC Statutory",
        "source": "ICAR Soil Health Card (SHC)",
        "optimalMin": 0.0,
        "optimalMax": 1.0,
        "displayMin": 0.0,
        "displayMax": 5.0,
        "safeRangeText": "< 1.0 dS/m (Normal)",
        "bands": [
            {"condition": "< 1.0", "status": "Normal", "label": "Normal"},
            {"condition": "1.0 - 2.0", "status": "Critical", "label": "Critical"},
            {"condition": "> 2.0 - 4.0", "status": "Injurious", "label": "Injurious"},
            {"condition": "> 4.0", "status": "Saline", "label": "Saline"},
        ],
    },
    {
        "key": "moisture",
        "name": "Soil Moisture",
        "unit": "%",
        "category": "Agronomic Prototype Threshold",
        "source": "Agronomic Prototype Threshold (EcoWings)",
        "optimalMin": 30.0,
        "optimalMax": 60.0,
        "displayMin": 0.0,
        "displayMax": 100.0,
        "safeRangeText": "30 - 60 % (Optimal)",
        "bands": [
            {"condition": "< 30", "status": "Low", "label": "Low"},
            {"condition": "30 - 60", "status": "Optimal", "label": "Optimal"},
            {"condition": "> 60", "status": "High", "label": "High"},
        ],
    },
    {
        "key": "humidity",
        "name": "Relative Humidity",
        "unit": "%",
        "category": "Agronomic Prototype Threshold",
        "source": "Agronomic Prototype Threshold (EcoWings)",
        "optimalMin": 40.0,
        "optimalMax": 70.0,
        "displayMin": 0.0,
        "displayMax": 100.0,
        "safeRangeText": "40 - 70 % (Optimal)",
        "bands": [
            {"condition": "< 40", "status": "Low", "label": "Low"},
            {"condition": "40 - 70", "status": "Optimal", "label": "Optimal"},
            {"condition": "> 70", "status": "High", "label": "High"},
        ],
    },
    {
        "key": "temperature",
        "name": "Temperature",
        "unit": "°C",
        "category": "Agronomic Prototype Threshold",
        "source": "Agronomic Prototype Threshold (EcoWings)",
        "optimalMin": 18.0,
        "optimalMax": 32.0,
        "displayMin": 0.0,
        "displayMax": 50.0,
        "safeRangeText": "18 - 32 °C (Optimal)",
        "bands": [
            {"condition": "< 18", "status": "Low", "label": "Low"},
            {"condition": "18 - 32", "status": "Optimal", "label": "Optimal"},
            {"condition": "> 32", "status": "High", "label": "High"},
        ],
    },
)

_SOIL_BY_KEY: dict[str, dict[str, Any]] = {}
for _soil in SOIL_TYPES:
    _SOIL_BY_KEY[_soil["id"].lower()] = _soil
    _SOIL_BY_KEY[_soil["name"].lower()] = _soil
for _alias, _target_id in {
    "alluvial soil": "alluvial",
    "black": "black-regur",
    "regur": "black-regur",
    "black cotton": "black-regur",
    "black cotton soil": "black-regur",
    "black (regur) soil": "black-regur",
    "red soil": "red",
    "red & yellow": "red",
    "red & yellow soil": "red",
    "red and yellow": "red",
    "red and yellow soil": "red",
    "laterite soil": "laterite",
    "arid": "arid-desert",
    "desert": "arid-desert",
    "arid soil": "arid-desert",
    "desert soil": "arid-desert",
    "arid / desert soil": "arid-desert",
    "forest": "forest-mountain",
    "mountain": "forest-mountain",
    "forest soil": "forest-mountain",
    "mountain soil": "forest-mountain",
    "mountain / forest soil": "forest-mountain",
    "forest & mountain soil": "forest-mountain",
}.items():
    _SOIL_BY_KEY[_alias] = next(s for s in SOIL_TYPES if s["id"] == _target_id)

_CROP_BY_KEY: dict[str, dict[str, Any]] = {}
for _crop in CROPS:
    _CROP_BY_KEY[_crop["id"].lower()] = _crop
    _CROP_BY_KEY[_crop["name"].lower()] = _crop
for _alias, _target_id in {
    "rice": "rice-paddy",
    "paddy": "rice-paddy",
    "dhan": "rice-paddy",
    "chickpea": "chickpea-chana",
    "chana": "chickpea-chana",
    "gram": "chickpea-chana",
    "bengal gram": "chickpea-chana",
    "gehun": "wheat",
    "kapas": "cotton",
    "sarson": "mustard",
    "peanut": "groundnut",
    "moongfali": "groundnut",
}.items():
    _CROP_BY_KEY[_alias] = next(c for c in CROPS if c["id"] == _target_id)

_AREA_UNIT_ALIASES: dict[str, str] = {
    "acre": "acre",
    "acres": "acre",
    "ac": "acre",
    "hectare": "hectare",
    "hectares": "hectare",
    "ha": "hectare",
}

_SCENARIO_PRESETS: dict[str, dict[str, Any]] = {
    "optimal": {
        "soilType": "Alluvial",
        "nitrogen": 325.0,
        "phosphorus": 19.0,
        "potassium": 210.0,
        "ph": 7.0,
        "ec": 0.42,
        "moisture": 48.0,
        "humidity": 56.0,
        "temperature": 25.0,
    },
    "acidic-low-npk": {
        "soilType": "Laterite",
        "nitrogen": 135.0,
        "phosphorus": 7.0,
        "potassium": 85.0,
        "ph": 5.2,
        "ec": 0.28,
        "moisture": 52.0,
        "humidity": 74.0,
        "temperature": 27.5,
    },
    "saline-alkaline": {
        "soilType": "Arid / Desert",
        "nitrogen": 155.0,
        "phosphorus": 11.0,
        "potassium": 310.0,
        "ph": 8.6,
        "ec": 2.45,
        "moisture": 24.0,
        "humidity": 35.0,
        "temperature": 34.5,
    },
}

_SENSOR_RNG = random.Random()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_utf8_text(raw: str, label: str) -> None:
    if "\x00" in raw:
        raise ValueError(f"{label} contains invalid null byte.")
    try:
        raw.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{label} contains invalid UTF-8 surrogate characters.") from exc


def resolve_soil_type(raw: Any) -> dict[str, Any]:
    """Normalize and validate an ICAR soil type name or alias."""
    if not isinstance(raw, str):
        raise ValueError("soilType is required and must be a valid ICAR soil type.")
    _validate_utf8_text(raw, "soilType")
    if not raw.strip():
        raise ValueError("soilType is required and must be a valid ICAR soil type.")
    found = _SOIL_BY_KEY.get(raw.strip().lower())
    if found is None:
        valid = ", ".join(s["name"] for s in SOIL_TYPES)
        raise ValueError(f"Unknown soilType '{raw}'. Expected one of: {valid}.")
    return found


def resolve_crop(raw: Any) -> dict[str, Any]:
    """Normalize and validate a supported Indian crop name or alias."""
    if not isinstance(raw, str):
        raise ValueError("targetCrop is required and must be a supported Indian crop.")
    _validate_utf8_text(raw, "targetCrop")
    if not raw.strip():
        raise ValueError("targetCrop is required and must be a supported Indian crop.")
    found = _CROP_BY_KEY.get(raw.strip().lower())
    if found is None:
        valid = ", ".join(c["name"] for c in CROPS)
        raise ValueError(f"Unknown targetCrop '{raw}'. Expected one of: {valid}.")
    return found


def normalize_area_unit(raw: Any) -> str:
    """Normalize areaUnit to 'acre' or 'hectare'."""
    if raw is None:
        return "acre"
    if not isinstance(raw, str):
        raise ValueError("areaUnit must be 'acre' or 'hectare'.")
    _validate_utf8_text(raw, "areaUnit")
    if not raw.strip():
        return "acre"
    normalized = _AREA_UNIT_ALIASES.get(raw.strip().lower())
    if normalized is None:
        raise ValueError(f"Unknown areaUnit '{raw}'. Expected 'acre' or 'hectare'.")
    return normalized


def _parse_finite_number(raw: Any, label: str) -> float:
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"{label} must be a finite numeric value.")
    if isinstance(raw, (int, float)):
        val = float(raw)
    elif isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned:
            raise ValueError(f"{label} is required.")
        try:
            val = float(cleaned)
        except ValueError as exc:
            raise ValueError(f"{label} must be a valid number.") from exc
    else:
        raise ValueError(f"{label} must be a finite numeric value.")
    if not math.isfinite(val):
        raise ValueError(f"{label} must be a finite number (NaN/Inf not allowed).")
    return val


def _validate_soil_metrics(payload: Mapping[str, Any]) -> dict[str, float]:
    nitrogen = _parse_finite_number(payload.get("nitrogen"), "nitrogen")
    phosphorus = _parse_finite_number(payload.get("phosphorus"), "phosphorus")
    potassium = _parse_finite_number(payload.get("potassium"), "potassium")
    ph = _parse_finite_number(payload.get("ph"), "ph")
    ec = _parse_finite_number(payload.get("ec"), "ec")
    moisture = _parse_finite_number(payload.get("moisture"), "moisture")
    humidity = _parse_finite_number(payload.get("humidity"), "humidity")
    temperature = _parse_finite_number(payload.get("temperature"), "temperature")

    if nitrogen < 0 or nitrogen > MAX_NITROGEN:
        raise ValueError(f"nitrogen must be between 0 and {int(MAX_NITROGEN)} kg/ha.")
    if phosphorus < 0 or phosphorus > MAX_PHOSPHORUS:
        raise ValueError(f"phosphorus must be between 0 and {int(MAX_PHOSPHORUS)} kg/ha.")
    if potassium < 0 or potassium > MAX_POTASSIUM:
        raise ValueError(f"potassium must be between 0 and {int(MAX_POTASSIUM)} kg/ha.")
    if ec < 0 or ec > MAX_EC:
        raise ValueError(f"ec must be between 0 and {int(MAX_EC)} dS/m.")
    if ph < 0.0 or ph > 14.0:
        raise ValueError("ph must be between 0 and 14.")
    if moisture < 0.0 or moisture > 100.0:
        raise ValueError("moisture must be between 0 and 100%.")
    if humidity < 0.0 or humidity > 100.0:
        raise ValueError("humidity must be between 0 and 100%.")
    if temperature < -10.0 or temperature > 65.0:
        raise ValueError("temperature must be between -10 and 65 °C.")

    return {
        "nitrogen": nitrogen,
        "phosphorus": phosphorus,
        "potassium": potassium,
        "ph": ph,
        "ec": ec,
        "moisture": moisture,
        "humidity": humidity,
        "temperature": temperature,
    }


def validate_soil_inputs(body: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize full soil analysis inputs, raising ValueError on invalid values."""
    if not isinstance(body, Mapping):
        raise ValueError("Request body must be a JSON object.")

    raw_mode = body.get("mode")
    if raw_mode is None or (isinstance(raw_mode, str) and not raw_mode.strip()):
        mode = "manual"
    elif isinstance(raw_mode, str) and raw_mode.strip().lower() in ("sensor", "manual"):
        mode = raw_mode.strip().lower()
    else:
        raise ValueError("mode must be 'sensor' or 'manual'.")

    soil = resolve_soil_type(body.get("soilType"))
    crop = resolve_crop(body.get("targetCrop"))

    area = _parse_finite_number(body.get("area"), "area")
    if area <= 0.0 or area > MAX_AREA:
        raise ValueError(f"area must be greater than 0 and <= {int(MAX_AREA)}.")
    area_unit = normalize_area_unit(body.get("areaUnit"))
    if area_unit == "acre":
        area_acres = area
        area_ha = area * ACRE_TO_HECTARE
    else:
        area_ha = area
        area_acres = area / ACRE_TO_HECTARE

    metrics = _validate_soil_metrics(body)

    return {
        "mode": mode,
        "soilType": soil["name"],
        "soilTypeId": soil["id"],
        "area": round(area, 6),
        "areaUnit": area_unit,
        "areaAcres": round(area_acres, 6),
        "areaHectares": round(area_ha, 6),
        "targetCrop": crop["name"],
        "targetCropId": crop["id"],
        **metrics,
    }


def get_metadata() -> dict[str, Any]:
    """Return authoritative soil types, crops, and 8 safe limits metadata."""
    return {
        "soilTypes": copy.deepcopy(list(SOIL_TYPES)),
        "crops": copy.deepcopy(list(CROPS)),
        "safeLimits": copy.deepcopy(list(SAFE_LIMITS)),
    }


def classify_parameter(key: str, value: float) -> tuple[str, str, str, str]:
    """Classify a parameter reading into (status, label, severity, guidance)."""
    if key == "nitrogen":
        if value < 280.0:
            return ("Low", "Low", "low", "Deficient available N (< 280 kg/ha). Apply STBR 1.25x split N + Nano-Urea.")
        if value <= 560.0:
            return ("Optimal", "Optimal / Medium", "optimal", "Within ICAR SHC medium range (280–560 kg/ha). Maintain split dose.")
        return ("High", "High", "high", "Excess available N (> 560 kg/ha). Skip basal Urea (0 kg) to prevent lodging and leaching.")

    if key == "phosphorus":
        if value < 10.0:
            return ("Low", "Low", "low", "Low Olsen-P (< 10 kg/ha). Apply STBR 1.25x basal DAP + PSB bio-fertilizer.")
        if value <= 25.0:
            return ("Optimal", "Optimal / Medium", "optimal", "Within ICAR SHC medium P range (10–25 kg/ha). Apply maintenance basal P.")
        return ("High", "High", "high", "High soil P (> 25 kg/ha). Skip basal DAP (0 kg) to prevent micronutrient lockup.")

    if key == "potassium":
        if value < 120.0:
            return ("Low", "Low", "low", "Low available K (< 120 kg/ha). Apply STBR 1.25x MOP for stalk & grain strength.")
        if value <= 280.0:
            return ("Optimal", "Optimal / Medium", "optimal", "Within ICAR SHC medium K range (120–280 kg/ha). Use balanced MOP.")
        return ("High", "High", "high", "High soil K (> 280 kg/ha). Skip basal MOP application (0 kg).")

    if key == "ph":
        if value < 6.5:
            return ("Acidic", "Acidic", "low", "Acidic soil (< 6.5 pH). Apply agricultural lime to restore nutrient uptake.")
        if value <= 7.5:
            return ("Optimal", "Optimal / Neutral", "optimal", "Neutral ICAR optimal window (6.5–7.5 pH) for maximum nutrient availability.")
        return ("Alkaline", "Alkaline", "high", "Alkaline soil (> 7.5 pH). Incorporate gypsum & organic compost to lower pH.")

    if key == "ec":
        if value < 1.0:
            return ("Normal", "Normal", "optimal", "Non-saline soil (< 1.0 dS/m). Safe for germination across all major crops.")
        if value <= 2.0:
            return ("Critical", "Critical", "high", "Critical salinity (1.0–2.0 dS/m). Sensitive crops may see germination dip; flush salts.")
        if value <= 4.0:
            return ("Injurious", "Injurious", "high", "Injurious salt buildup (> 2.0–4.0 dS/m). Apply gypsum and improve field drainage.")
        return ("Saline", "Saline", "high", "Saline soil (> 4.0 dS/m). Leach salts with good-quality irrigation and grow tolerant crops.")

    if key == "moisture":
        if value < 30.0:
            return ("Low", "Low", "low", "Moisture below 30%. Schedule irrigation before basal/top-dress fertilizer application.")
        if value <= 60.0:
            return ("Optimal", "Optimal", "optimal", "Optimal root-zone moisture (30–60%) for nutrient uptake and spraying.")
        return ("High", "High", "high", "Excess moisture (> 60%). Pause irrigation and clear surface drainage to prevent root rot.")

    if key == "humidity":
        if value < 40.0:
            return ("Low", "Low", "low", "Dry air (< 40% RH). Prefer early-morning drone spraying to limit droplet evaporation.")
        if value <= 70.0:
            return ("Optimal", "Optimal", "optimal", "Ideal relative humidity (40–70%) for foliar absorption and crop canopy health.")
        return ("High", "High", "high", "High humidity (> 70% RH). Scout leaves for fungal disease before any foliar application.")

    if key == "temperature":
        if value < 18.0:
            return ("Low", "Low", "low", "Cool temperature (< 18 °C). Favor Rabi crops and time foliar sprays for midday warmth.")
        if value <= 32.0:
            return ("Optimal", "Optimal", "optimal", "Optimal temperature window (18–32 °C) for active growth and drone spraying.")
        return ("High", "High", "high", "Heat stress (> 32 °C). Spray only at dawn/dusk and apply light mulching to conserve moisture.")

    raise ValueError(f"Unsupported soil parameter '{key}'.")


def build_safe_limits_comparison(inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Evaluate all 8 measured parameters against SAFE_LIMITS."""
    comparisons: list[dict[str, Any]] = []
    for limit in SAFE_LIMITS:
        key = limit["key"]
        val = float(inputs[key])
        status, label, severity, guidance = classify_parameter(key, val)
        comparisons.append(
            {
                "key": key,
                "name": limit["name"],
                "unit": limit["unit"],
                "value": val,
                "status": status,
                "label": label,
                "severity": severity,
                "category": limit["category"],
                "source": limit["source"],
                "optimalMin": limit["optimalMin"],
                "optimalMax": limit["optimalMax"],
                "displayMin": limit["displayMin"],
                "displayMax": limit["displayMax"],
                "safeRangeText": limit["safeRangeText"],
                "guidance": guidance,
            }
        )
    return comparisons


def _score_crops(inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    soil_name = inputs["soilType"]
    ph = float(inputs["ph"])
    ec = float(inputs["ec"])
    moisture = float(inputs["moisture"])
    temp = float(inputs["temperature"])

    scored: list[dict[str, Any]] = []
    for crop in CROPS:
        score = 0
        reasons: list[str] = []

        if soil_name in crop["preferredSoils"]:
            score += 30
            reasons.append(f"Thrives in {soil_name} soil")
        else:
            score += 10

        if crop["phMin"] <= ph <= crop["phMax"]:
            score += 25
            reasons.append("pH in ideal crop range")
        else:
            dist = min(abs(ph - crop["phMin"]), abs(ph - crop["phMax"]))
            score += max(0, round(25 - dist * 12))

        if ec <= crop["ecMax"]:
            score += 15
            reasons.append("EC within salinity tolerance")
        else:
            score += max(0, round(15 - (ec - crop["ecMax"]) * 8))

        if crop["moistureMin"] <= moisture <= crop["moistureMax"]:
            score += 15
            reasons.append("Moisture fits crop demand")
        else:
            dist_m = min(abs(moisture - crop["moistureMin"]), abs(moisture - crop["moistureMax"]))
            score += max(0, round(15 - dist_m * 0.5))

        if crop["tempMin"] <= temp <= crop["tempMax"]:
            score += 15
            reasons.append("Temperature suited")
        else:
            dist_t = min(abs(temp - crop["tempMin"]), abs(temp - crop["tempMax"]))
            score += max(0, round(15 - dist_t * 1.2))

        score = max(0, min(100, int(score)))
        if score >= 80:
            suitability = "Highly Suitable"
        elif score >= 60:
            suitability = "Suitable"
        else:
            suitability = "Moderate (With Remediation)"

        scored.append(
            {
                "id": crop["id"],
                "crop": crop["name"],
                "hindiName": crop["hindiName"],
                "season": crop["season"],
                "score": score,
                "suitability": suitability,
                "reason": "; ".join(reasons) if reasons else "Requires soil & moisture adjustment",
            }
        )

    scored.sort(key=lambda item: (-item["score"], item["crop"]))
    return scored[:5]


def calculate_recommendations(
    inputs: Mapping[str, Any],
    comparisons: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute deterministic STBR fertilizers, amendments, chemical savings, produce, and actions."""
    crop = resolve_crop(inputs["targetCrop"])
    area_ha = float(inputs["areaHectares"])
    area_acres = float(inputs["areaAcres"])

    status_by_key = {item["key"]: item["status"] for item in comparisons}
    n_status = status_by_key["nitrogen"]
    p_status = status_by_key["phosphorus"]
    k_status = status_by_key["potassium"]
    ph_status = status_by_key["ph"]
    ec_status = status_by_key["ec"]
    moisture_status = status_by_key["moisture"]
    humidity_status = status_by_key["humidity"]
    temp_status = status_by_key["temperature"]

    n_factor = STBR_FACTORS[n_status]
    p_factor = STBR_FACTORS[p_status]
    k_factor = STBR_FACTORS[k_status]

    req_n = crop["targetN"] * n_factor * area_ha
    req_p = crop["targetP2O5"] * p_factor * area_ha
    req_k = crop["targetK2O"] * k_factor * area_ha

    # DAP (18% N, 46% P2O5) first -> deduct N supplied by DAP before Urea (46% N), clamped >= 0
    dap_kg = req_p / 0.46
    n_from_dap = dap_kg * 0.18
    remaining_n = max(0.0, req_n - n_from_dap)
    urea_kg = remaining_n / 0.46
    mop_kg = req_k / 0.60

    # Blanket excessive farmer application for savings benchmark
    blk_n = crop["targetN"] * BLANKET_MULTIPLIERS["nitrogen"] * area_ha
    blk_p = crop["targetP2O5"] * BLANKET_MULTIPLIERS["phosphorus"] * area_ha
    blk_k = crop["targetK2O"] * BLANKET_MULTIPLIERS["potassium"] * area_ha
    blk_dap_kg = blk_p / 0.46
    blk_urea_kg = max(0.0, blk_n - (blk_dap_kg * 0.18)) / 0.46
    blk_mop_kg = blk_k / 0.60

    blanket_chemical_kg = round(blk_urea_kg + blk_dap_kg + blk_mop_kg, 2)
    recommended_chemical_kg = round(urea_kg + dap_kg + mop_kg, 2)
    chemical_saved_kg = round(max(0.0, blanket_chemical_kg - recommended_chemical_kg), 2)
    reduction_percent = (
        round((chemical_saved_kg / blanket_chemical_kg) * 100.0, 2)
        if blanket_chemical_kg > 0
        else 0.0
    )

    ph = float(inputs["ph"])
    ec = float(inputs["ec"])

    if ph < 5.5:
        lime_kg = 500.0 * area_ha
    elif ph < 6.0:
        lime_kg = 350.0 * area_ha
    elif ph < 6.5:
        lime_kg = 200.0 * area_ha
    else:
        lime_kg = 0.0

    if ph > 8.5 or ec > 2.5:
        gypsum_kg = 500.0 * area_ha
    elif ph > 8.0 or ec > 2.0:
        gypsum_kg = 300.0 * area_ha
    elif ph > 7.5:
        gypsum_kg = 200.0 * area_ha
    else:
        gypsum_kg = 0.0

    if ph >= 7.5 or crop["name"] in ("Rice / Paddy", "Wheat", "Maize"):
        zinc_kg = 25.0 * area_ha
    elif ph >= 7.0:
        zinc_kg = 12.5 * area_ha
    else:
        zinc_kg = 0.0

    if remaining_n > 0.0:
        nano_mult = 1.2 if n_status == "Low" else (1.0 if n_status == "Optimal" else 0.5)
        nano_urea_bottles = round(area_acres * nano_mult, 2)
    else:
        nano_urea_bottles = 0.0

    fertilizers = {
        "ureaKg": round(urea_kg, 2),
        "ureaBags45kg": round(urea_kg / 45.0, 2),
        "dapKg": round(dap_kg, 2),
        "dapBags50kg": round(dap_kg / 50.0, 2),
        "mopKg": round(mop_kg, 2),
        "mopBags50kg": round(mop_kg / 50.0, 2),
        "limeKg": round(lime_kg, 2),
        "gypsumKg": round(gypsum_kg, 2),
        "zincSulphateKg": round(zinc_kg, 2),
        "nanoUreaBottles": nano_urea_bottles,
        "blanketChemicalKg": blanket_chemical_kg,
        "recommendedChemicalKg": recommended_chemical_kg,
        "chemicalSavedKg": chemical_saved_kg,
        "reductionPercent": reduction_percent,
    }
    for fert_key, fert_val in fertilizers.items():
        if not isinstance(fert_val, (int, float)) or not math.isfinite(fert_val):
            raise ValueError(f"Computed fertilizer value '{fert_key}' is not finite.")

    suitable_produce = _score_crops(inputs)

    actions: list[str] = []
    if n_status == "High":
        actions.append(
            f"Nitrogen is High ({inputs['nitrogen']} kg/ha): skip basal Urea application "
            f"({fertilizers['ureaKg']} kg) and rely on existing soil N reserves to avoid lodging and leaching."
        )
    elif n_status == "Low":
        actions.append(
            f"Nitrogen is Low ({inputs['nitrogen']} kg/ha): split {fertilizers['ureaKg']} kg Urea "
            f"across 2–3 doses and schedule {fertilizers['nanoUreaBottles']} bottles (500 ml) of Nano-Urea foliar drone spray."
        )
    else:
        actions.append(
            f"Apply balanced {fertilizers['ureaKg']} kg Urea ({fertilizers['ureaBags45kg']} bags of 45 kg), "
            f"{fertilizers['dapKg']} kg DAP ({fertilizers['dapBags50kg']} bags of 50 kg), and "
            f"{fertilizers['mopKg']} kg MOP ({fertilizers['mopBags50kg']} bags of 50 kg) in split stages."
        )

    if p_status == "High" or k_status == "High":
        actions.append(
            "Soil P or K exceeds ICAR medium limits: skip basal DAP/MOP application (0 kg for High nutrients) "
            "to avoid nutrient lockup and save input cost."
        )
    elif p_status == "Low":
        actions.append(
            "Phosphorus is Low (< 10 kg/ha): place DAP near the root zone at sowing and coat seeds with PSB (Phosphate Solubilizing Bacteria)."
        )

    if ph_status == "Acidic":
        actions.append(
            f"Soil is Acidic (pH {inputs['ph']}): incorporate {fertilizers['limeKg']} kg agricultural lime "
            "2–3 weeks before sowing to raise pH toward 6.5."
        )
    elif ph_status == "Alkaline":
        actions.append(
            f"Soil is Alkaline (pH {inputs['ph']}): apply {fertilizers['gypsumKg']} kg gypsum with well-rotted FYM/compost "
            "and green manuring to unlock micronutrients."
        )

    if ec_status in ("Critical", "Injurious", "Saline"):
        actions.append(
            f"EC is {ec_status} ({inputs['ec']} dS/m): flush soluble salts with light pre-sowing irrigation, "
            "improve sub-surface drainage, and prefer salt-tolerant varieties."
        )

    if moisture_status == "Low":
        actions.append(
            f"Soil Moisture is Low ({inputs['moisture']}%): irrigate lightly before fertilizer application to prevent volatilization."
        )
    elif moisture_status == "High":
        actions.append(
            f"Soil Moisture is High ({inputs['moisture']}%): open field drainage channels before applying top-dress fertilizers."
        )

    if humidity_status == "High":
        actions.append(
            f"High Relative Humidity ({inputs['humidity']}%): monitor foliage for fungal blight and schedule EcoWings precision drone spraying during dry morning hours."
        )
    elif temp_status == "High":
        actions.append(
            f"High Temperature ({inputs['temperature']} °C): schedule foliar drone sprays before 9:00 AM or after 4:30 PM and retain crop residue mulch."
        )

    if crop["name"] in ("Chickpea (Chana)", "Soybean", "Groundnut"):
        actions.append(
            f"Legume Bio-fertilizer Boost: inoculate {crop['name']} seeds with Rhizobium + PSB to enhance biological nitrogen fixation."
        )
    else:
        actions.append(
            f"Precision Stewardship: adopting STBR saves {chemical_saved_kg} kg ({reduction_percent}%) of synthetic fertilizer vs blanket practice; book EcoWings drone spraying for uniform foliar coverage."
        )

    return {
        "fertilizers": fertilizers,
        "suitableProduce": suitable_produce,
        "actions": actions,
    }


def analyze_soil(body: Mapping[str, Any]) -> dict[str, Any]:
    """Validate inputs, evaluate 8 safe limits, and return complete deterministic recommendations."""
    inputs = validate_soil_inputs(body)
    comparisons = build_safe_limits_comparison(inputs)
    for item in comparisons:
        val = item.get("value")
        if not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f"Computed safe limit value for '{item.get('key')}' is not finite.")
    recommendations = calculate_recommendations(inputs, comparisons)
    for fert_key, fert_val in recommendations["fertilizers"].items():
        if not isinstance(fert_val, (int, float)) or not math.isfinite(fert_val):
            raise ValueError(f"Computed fertilizer value '{fert_key}' is not finite.")
    return {
        "inputs": inputs,
        "safeLimitsComparison": comparisons,
        "recommendations": recommendations,
    }


def _simulated_reading_for_preset(preset: str, remote_configured: bool, note: str) -> dict[str, Any]:
    cleaned = (preset or "").strip().lower()
    if cleaned in _SCENARIO_PRESETS:
        base = dict(_SCENARIO_PRESETS[cleaned])
        soil_name = base.pop("soilType")
    else:
        soil = _SOIL_BY_KEY.get(cleaned) or SOIL_TYPES[0]
        soil_name = soil["name"]
        base = dict(soil["defaultReading"])

    def jitter(val: float, pct: float, lo: float, hi: float, decimals: int = 1) -> float:
        delta = max(abs(val) * pct, 0.02 if decimals > 1 else 0.5)
        jittered = val + _SENSOR_RNG.uniform(-delta, delta)
        return round(max(lo, min(hi, jittered)), decimals)

    reading = {
        "nitrogen": jitter(base["nitrogen"], 0.04, 10.0, 900.0, 1),
        "phosphorus": jitter(base["phosphorus"], 0.06, 1.0, 120.0, 1),
        "potassium": jitter(base["potassium"], 0.04, 10.0, 700.0, 1),
        "ph": jitter(base["ph"], 0.02, 3.0, 10.5, 2),
        "ec": jitter(base["ec"], 0.05, 0.05, 6.0, 2),
        "moisture": jitter(base["moisture"], 0.05, 5.0, 95.0, 1),
        "humidity": jitter(base["humidity"], 0.04, 10.0, 95.0, 1),
        "temperature": jitter(base["temperature"], 0.04, 2.0, 50.0, 1),
        "soilType": soil_name,
        "capturedAt": _utc_now_iso(),
    }
    return {
        "source": "simulated",
        "remoteConfigured": remote_configured,
        "sensorNote": note,
        "reading": reading,
    }


def _validate_remote_reading(raw: Any, fallback_soil: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("Remote sensor response must be a JSON object.")

    source_dict: Mapping[str, Any] = (
        raw["reading"] if isinstance(raw.get("reading"), Mapping) else raw
    )
    metrics = _validate_soil_metrics(source_dict)

    raw_soil = source_dict.get("soilType") or raw.get("soilType") or fallback_soil
    try:
        soil_name = resolve_soil_type(raw_soil)["name"]
    except ValueError:
        soil_name = fallback_soil

    raw_captured = source_dict.get("capturedAt") or raw.get("capturedAt")
    if isinstance(raw_captured, str):
        _validate_utf8_text(raw_captured, "capturedAt")
    captured_at = (
        raw_captured.strip()
        if isinstance(raw_captured, str) and raw_captured.strip()
        else _utc_now_iso()
    )

    return {
        **metrics,
        "soilType": soil_name,
        "capturedAt": captured_at,
    }


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block all HTTP 3xx redirects for remote sensor requests."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def _set_response_socket_timeout(resp: Any, timeout_sec: float) -> None:
    bounded = max(0.01, timeout_sec)
    fp = getattr(resp, "fp", None)
    raw = getattr(fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is not None and hasattr(sock, "settimeout"):
        sock.settimeout(bounded)


def get_sensor_reading(preset: str = "") -> dict[str, Any]:
    """Fetch reading from remote ECOWINGS_SENSOR_URL (<= 1.5s) or fall back to simulated telemetry."""
    sensor_url = get_sensor_url()
    cleaned_preset = (preset or "").strip()
    fallback_soil_obj = _SOIL_BY_KEY.get(cleaned_preset.lower()) or SOIL_TYPES[0]
    fallback_soil_name = fallback_soil_obj["name"]

    if not sensor_url:
        return _simulated_reading_for_preset(
            cleaned_preset,
            remote_configured=False,
            note=(
                "No live remote sensor database configured (ECOWINGS_SENSOR_URL unset). "
                "Generated realistic simulated Indian field telemetry."
            ),
        )

    parsed = urllib.parse.urlparse(sensor_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return _simulated_reading_for_preset(
            cleaned_preset,
            remote_configured=True,
            note="Configured ECOWINGS_SENSOR_URL is not a valid HTTP/HTTPS endpoint; using simulated sensor fallback.",
        )

    target_url = sensor_url
    if cleaned_preset:
        sep = "&" if "?" in target_url else "?"
        target_url = f"{target_url}{sep}preset={urllib.parse.quote(cleaned_preset)}"

    req = urllib.request.Request(
        target_url,
        headers={"Accept": "application/json", "User-Agent": "EcoWings-SoilSensor/1.0"},
        method="GET",
    )
    opener = urllib.request.build_opener(_NoRedirectHandler())
    deadline = time.monotonic() + SENSOR_TIMEOUT_SECONDS
    try:
        with opener.open(req, timeout=SENSOR_TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", 200)
            if status < 200 or status >= 300:
                raise ValueError(f"Remote sensor returned HTTP {status}")
            chunks: list[bytes] = []
            total_bytes = 0
            while total_bytes < MAX_REMOTE_SENSOR_BYTES:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Remote sensor read deadline exceeded")
                _set_response_socket_timeout(resp, remaining)
                to_read = min(8192, MAX_REMOTE_SENSOR_BYTES - total_bytes)
                chunk = resp.read1(to_read) if hasattr(resp, "read1") else resp.read(to_read)
                if not chunk:
                    break
                chunks.append(chunk)
                total_bytes += len(chunk)
            if total_bytes >= MAX_REMOTE_SENSOR_BYTES:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Remote sensor read deadline exceeded")
                _set_response_socket_timeout(resp, remaining)
                extra = resp.read1(1) if hasattr(resp, "read1") else resp.read(1)
                if extra:
                    raise ValueError("Remote sensor response exceeded 64 KiB limit")
            payload_bytes = b"".join(chunks)
        decoded = json.loads(payload_bytes.decode("utf-8"))
        reading = _validate_remote_reading(decoded, fallback_soil_name)
        return {
            "source": "remote",
            "remoteConfigured": True,
            "sensorNote": f"Live reading fetched from configured remote sensor endpoint ({parsed.netloc}).",
            "reading": reading,
        }
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        ValueError,
        OSError,
    ) as exc:
        return _simulated_reading_for_preset(
            cleaned_preset,
            remote_configured=True,
            note=f"Remote sensor unavailable ({exc}); using simulated sensor fallback.",
        )
