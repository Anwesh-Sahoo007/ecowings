# EcoWings — Technologies & Architecture Documentation

## 1. System Architecture Overview

EcoWings is engineered as a **zero-dependency, single-command local web application** built on **Python 3.12** standard library modules on the backend and **Vanilla HTML5 / CSS3 / ES6+ JavaScript** on the frontend. There are no external Python packages, Node build chains, or third-party database servers required to run or test the platform.

- **Startup Command:** `python app.py`
- **Default Bind Address:** `http://127.0.0.1:8000` (configurable via `ECOWINGS_PORT`)
- **Database Directory:** `./data` (configurable via `ECOWINGS_DATA_DIR`)

---

## 2. Backend Technologies (Python 3.12 Stdlib)

| Module / Capability | Purpose in EcoWings |
|---|---|
| `http.server.ThreadingHTTPServer` & `BaseHTTPRequestHandler` | Multi-threaded HTTP/1.1 server serving clean HTML routes, UTF-8 static assets, and JSON REST APIs with path-traversal protection (`is_relative_to`) and payload size limits. |
| `sqlite3` | Embedded ACID-compliant relational storage across three physically isolated database files (`bookings.db`, `soil_analytics.db`, `forum.db`). |
| `json` | Request/response serialization and generation of human-readable UTF-8 `.json` mirrors (`ensure_ascii=False, indent=2`). |
| `hmac`, `hashlib`, `secrets`, `base64`, `http.cookies` | Constant-time credential verification, per-data-dir HMAC-SHA256 secret generation, signed `HttpOnly` session cookies (`ecowings_session`), and token header authentication (`X-EcoWings-Token` / `Authorization: Bearer`). |
| `threading` & `contextlib` | Per-database `threading.RLock` concurrency control and guaranteed connection closing via `contextlib.closing` / `db_transaction`. |
| `urllib.request` & `urllib.parse` | URL/query parsing and optional remote soil sensor polling (`ECOWINGS_SENSOR_URL`) with timeout fallback. |
| `pathlib`, `os`, `datetime` | Cross-platform path handling, dynamic environment resolution, atomic `os.replace` writes, and UTC ISO-8601 timestamps. |
| `unittest` | Automated unit, database isolation, RBAC, and live HTTP server integration tests using isolated `tempfile.TemporaryDirectory()` data directories. |

---

## 3. Frontend Technologies

- **HTML5:** Semantic structure with `<meta charset="utf-8">` across all pages and clean route resolution (`/`, `/forum`, `/booking`, `/soil-dashboard`).
- **CSS3 (`frontend/css/styles.css`, `frontend/css/landing.css`):**
  - Custom properties (`:root` design tokens) implementing the EcoWings white primary (`#FFFFFF`, `#F6FAF7`) and green secondary (`#14532D`, `#1B7A43`, `#22C55E`) palette.
  - Semi-transparent colour ribbons (`rgba(27, 122, 67, 0.10)`, `rgba(34, 197, 94, 0.14)`, `rgba(234, 179, 8, 0.10)`, `rgba(20, 184, 166, 0.10)`).
  - Responsive CSS Grid layouts including desktop 3-column support (`.ew-grid-3`) and mobile breakpoints (`1024px`, `768px`).
  - Devanagari-capable sans-serif font stack (`'Inter', 'Noto Sans Devanagari', 'Nirmala UI', 'Segoe UI', ...`) with `1.6` line height to prevent Hindi vowel sign clipping.
- **ES6+ Vanilla JavaScript (`frontend/js/common.js` & page modules):**
  - Shared `window.EcoWings` namespace and `ecowingsFetch()` wrapper sending `credentials: 'same-origin'` with the `HttpOnly` session cookie (`ecowings_session`) and UTF-8 JSON payloads.
  - Shared sticky navigation bar, active route highlighting, preset role-switcher modal, toast notifications, and `ecowings:auth-changed` custom event broadcasting.

---

## 4. Bilingual UTF-8 Pipeline (English & Hindi Devanagari)

EcoWings guarantees end-to-end UTF-8 preservation for both English and Hindi (Devanagari) content:
1. **Frontend:** UTF-8 HTML documents, `Noto Sans Devanagari` / `Nirmala UI` font support, and `Content-Type: application/json; charset=utf-8` requests.
2. **HTTP Layer:** All HTML, CSS, JS, and JSON responses explicitly emit `charset=utf-8`.
3. **Database & JSON Mirrors:** SQLite stores UTF-8 text natively, and `sync_json_mirror()` writes pretty-printed JSON with `ensure_ascii=False` so Hindi text remains directly readable in `.json` files without `\uXXXX` escaping.

---

## 5. Database Isolation & Dual Persistence Layer

EcoWings maintains **three physically separate databases** in `get_data_dir()` (`./data` by default):

| Logical DB | SQLite File | Human-Readable Mirror | Access & Purpose |
|---|---|---|---|
| `bookings` | `bookings.db` | `bookings.json` | Stores farmer service bookings and CRM follow-up statuses. Admin-only read/update (`GET`/`PATCH /api/admin/bookings*`); starts clean/empty on startup. |
| `soil_analytics` | `soil_analytics.db` | `soil_analytics.json` | Stores soil test telemetry/manual parameters, safe-limit evaluations, and fertilizer recommendations. Admin-only analytics read (`GET /api/admin/soil-records`); starts clean/empty on startup. |
| `forum` | `forum.db` | `forum.json` | Stores Pan-India and 36 State/UT community posts and replies; idempotently pre-seeded with bilingual English & Hindi threads on startup. |

**Reliability Measures:**
- `PRAGMA journal_mode = DELETE` prevents `-wal` / `-shm` sidecar sync conflicts under Windows OneDrive folders.
- Per-DB `threading.RLock` serializes writes per database without blocking independent databases.
- Atomic `os.replace()` writes JSON mirrors via process/thread-unique temp files with `os.fsync()` and transient `PermissionError` retry handling.

---

## 6. Security & Role-Based Access Control (RBAC)

- **HMAC-SHA256 Signed Sessions:** Tokens contain `{uid, email, role, name, state, iat, exp}` signed with a 256-bit key stored in `<data_dir>/.auth_secret` (or overridden via `ECOWINGS_AUTH_SECRET`).
- **Dual Transport:** Browser sessions use `HttpOnly; SameSite=Lax; Path=/` cookies (`ecowings_session`), while API clients and SPA requests also support `X-EcoWings-Token` and `Authorization: Bearer` headers.
- **Preset Showcase Accounts:** Four clearly labeled demo roles (`farmer`, `admin`, `expert`, `mentor`) allow instant validation of farmer vs. restricted Admin/CRM workflows.
- **Server-Side Enforcement:** `require_admin(user)` enforces `401 Unauthorized` (unauthenticated) and `403 Forbidden` (authenticated non-admin) on all `/api/admin/*` endpoints.

---

## 7. Agronomy & Sensor Methodology

- **Statutory Soil Limits:** Nitrogen (`N`), Phosphorus (`P`), Potassium (`K`), `pH`, and Electrical Conductivity (`EC`) follow **ICAR Soil Health Card (SHC)** classifications (`Low` / `Optimal` / `High`).
- **Environmental Prototype Thresholds:** Moisture, relative humidity, and soil/ambient temperature use clearly labeled **Agronomic Prototype Thresholds** tailored to Indian field conditions.
- **Sensor Integration & Fallback:** When `ECOWINGS_SENSOR_URL` is configured and reachable within timeout, live telemetry is fetched; otherwise, the backend transparently falls back to deterministic/simulated Indian soil sensor readings (`source: "simulated"`).
- **Fertilizer Optimization:** Calculates exact Urea, DAP, MOP, Lime, Gypsum, Zinc Sulphate, and Nano Urea quantities scaled to field area and crop targets, reporting chemical savings vs. conventional blanket overuse.

---

## 8. Project Directory Layout

```text
EcoWings/
├── VISION_AND_MISSION.md
├── TECHNOLOGIES.md
├── app.py
├── backend/
│   ├── __init__.py
│   ├── config.py
│   ├── db.py
│   ├── auth.py
│   ├── server.py
│   ├── routes_forum.py
│   ├── routes_booking.py
│   ├── routes_soil.py
│   └── agronomy.py
├── data/                        # Auto-created on server startup
│   ├── bookings.db / bookings.json
│   ├── soil_analytics.db / soil_analytics.json
│   └── forum.db / forum.json
├── frontend/
│   ├── index.html
│   ├── forum.html
│   ├── booking.html
│   ├── soil-dashboard.html
│   ├── css/
│   │   ├── styles.css
│   │   └── landing.css
│   └── js/
│       ├── common.js
│       ├── forum.js
│       ├── booking.js
│       └── soil-dashboard.js
└── tests/
    ├── test_foundation.py
    ├── test_landing.py
    ├── test_forum.py
    ├── test_booking.py
    ├── test_soil.py
    ├── test_tier5_adversarial.py
    └── e2e/
        ├── harness.py
        ├── test_tier1_features.py
        ├── test_tier2_boundaries.py
        ├── test_tier3_combinations.py
        ├── test_tier4_workflows.py
        └── verify_rendered_e2e.mjs
```

---

## 9. Configuration, Startup & Verification Guide

- **Environment Variables:**
  - `ECOWINGS_PORT` — HTTP server port (default: `8000`)
  - `ECOWINGS_DATA_DIR` — Directory for `.db`, `.json`, and `.auth_secret` files (default: `./data`)
  - `ECOWINGS_SENSOR_URL` — Optional HTTP JSON endpoint for external soil sensor telemetry
  - `ECOWINGS_AUTH_SECRET` — Optional explicit HMAC signing secret
- **Run Application:**
  ```powershell
  python app.py
  ```
- **Run Automated Tests:**
  ```powershell
  python -m unittest discover -s tests -v
  ```
  All tests dynamically configure `ECOWINGS_DATA_DIR` inside `tempfile.TemporaryDirectory()` so running the test suite never pollutes `./data`.
