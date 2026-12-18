"""Opaque-box E2E test harness for EcoWings.

Strictly interacts with the application via external subprocess execution,
HTTP/HTML/CSS/JS endpoints, UTF-8 JSON mirrors, read-only SQLite inspection,
and headless Chrome CDP (via verify_rendered_e2e.mjs). Never imports `app` or
`backend.*`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import http.cookiejar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CHROME_PATH = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

PRESETS: dict[str, dict[str, str]] = {
    "farmer": {
        "email": "ramesh.farmer@ecowings.in",
        "password": "Farmer@123",
        "role": "farmer",
        "name": "Ramesh Kumar",
        "state": "Uttar Pradesh",
    },
    "admin": {
        "email": "admin.crm@ecowings.in",
        "password": "Admin@123",
        "role": "admin",
        "name": "Priya Sharma (EcoWings CRM)",
        "state": "Delhi",
    },
    "expert": {
        "email": "dr.patel@ecowings.in",
        "password": "Expert@123",
        "role": "expert",
        "name": "Dr. Anand Patel",
        "state": "Gujarat",
    },
    "mentor": {
        "email": "meena.mentor@ecowings.in",
        "password": "Mentor@123",
        "role": "mentor",
        "name": "Meena Devi",
        "state": "Maharashtra",
    },
}

CLEAN_ROUTES = ("/", "/forum", "/booking", "/soil-dashboard")
HTML_ALIAS_ROUTES = ("/index.html", "/forum.html", "/booking.html", "/soil-dashboard.html")
SERVICE_TYPES = (
    "soil_testing",
    "drone_spraying",
    "machinery_spraying",
    "combo_soil_and_spray",
)
BOOKING_STATUSES = (
    "Pending",
    "Contacted",
    "Confirmed",
    "Scheduled",
    "Completed",
    "Cancelled",
)


def find_free_port() -> int:
    """Allocate an ephemeral free TCP port on 127.0.0.1."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _rmtree_with_retry(path: Path, max_retries: int = 12, delay: float = 0.15) -> None:
    """Remove a directory tree, retrying briefly on transient Windows file locks."""
    target = Path(path)
    if not target.exists():
        return
    for attempt in range(max_retries):
        try:
            shutil.rmtree(target)
            return
        except (PermissionError, OSError):
            if attempt + 1 >= max_retries:
                break
            time.sleep(delay)
    shutil.rmtree(target, ignore_errors=True)


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    raw: bytes
    text: str
    json: Any

    def header(self, name: str, default: str = "") -> str:
        target = name.lower()
        for k, v in self.headers.items():
            if k.lower() == target:
                return v
        return default

    def header_values(self, name: str) -> list[str]:
        target = name.lower()
        return [v for k, v in self.headers.items() if k.lower() == target]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class EcoWingsServer:
    """Manages an isolated `python app.py` subprocess on an ephemeral port."""

    def __init__(
        self,
        data_dir: Path | None = None,
        extra_env: dict[str, str | None] | None = None,
        startup_timeout: float = 15.0,
    ) -> None:
        if data_dir is None:
            self.data_dir = Path(tempfile.mkdtemp(prefix="ecowings_e2e_"))
            self.owns_data_dir = True
        else:
            self.data_dir = Path(data_dir)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.owns_data_dir = False

        self.extra_env = dict(extra_env or {})
        self.startup_timeout = startup_timeout
        self.port: int = 0
        self.base_url: str = ""
        self.proc: subprocess.Popen[bytes] | None = None
        self._stdout_file: Any = None
        self._stderr_file: Any = None

    def _read_log_tails(self) -> tuple[str, str]:
        out_tail = ""
        err_tail = ""
        try:
            if self._stdout_file is not None:
                self._stdout_file.flush()
                self._stdout_file.seek(0)
                out_tail = self._stdout_file.read().decode("utf-8", errors="replace")[-3000:]
        except OSError:
            pass
        try:
            if self._stderr_file is not None:
                self._stderr_file.flush()
                self._stderr_file.seek(0)
                err_tail = self._stderr_file.read().decode("utf-8", errors="replace")[-3000:]
        except OSError:
            pass
        return out_tail, err_tail

    def start(self) -> "EcoWingsServer":
        app_entry = PROJECT_ROOT / "app.py"
        if not app_entry.is_file():
            self.stop(remove_data=self.owns_data_dir)
            raise FileNotFoundError(f"Expected EcoWings entry point at {app_entry}")

        self.port = find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"

        env = dict(os.environ)
        env.pop("ECOWINGS_SENSOR_URL", None)
        env["ECOWINGS_PORT"] = str(self.port)
        env["ECOWINGS_DATA_DIR"] = str(self.data_dir)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        for k, v in self.extra_env.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = str(v)

        self._stdout_file = tempfile.TemporaryFile(mode="w+b")
        self._stderr_file = tempfile.TemporaryFile(mode="w+b")

        try:
            self.proc = subprocess.Popen(
                [sys.executable, str(app_entry)],
                cwd=str(PROJECT_ROOT),
                env=env,
                stdout=self._stdout_file,
                stderr=self._stderr_file,
            )

            deadline = time.monotonic() + self.startup_timeout
            health_url = f"{self.base_url}/api/health"
            last_error: str = "no response"

            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    out_tail, err_tail = self._read_log_tails()
                    rc = self.proc.returncode
                    self.stop(remove_data=self.owns_data_dir)
                    raise RuntimeError(
                        f"app.py exited prematurely with code {rc}.\n"
                        f"STDOUT:\n{out_tail}\nSTDERR:\n{err_tail}"
                    )
                try:
                    req = urllib.request.Request(health_url, method="GET")
                    with urllib.request.urlopen(req, timeout=1.0) as resp:
                        if resp.status == 200:
                            payload = json.loads(resp.read().decode("utf-8"))
                            if isinstance(payload, dict) and payload.get("status") == "ok":
                                return self
                            last_error = f"unexpected health payload: {payload!r}"
                        else:
                            last_error = f"HTTP {resp.status}"
                except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                    last_error = str(exc)
                time.sleep(0.1)

            out_tail, err_tail = self._read_log_tails()
            self.stop(remove_data=self.owns_data_dir)
            raise RuntimeError(
                f"Timed out waiting for {health_url} ({last_error}).\n"
                f"STDOUT:\n{out_tail}\nSTDERR:\n{err_tail}"
            )
        except Exception:
            self.stop(remove_data=self.owns_data_dir)
            raise

    def stop(self, remove_data: bool = True) -> None:
        if self.proc is not None:
            pid = self.proc.pid
            if self.proc.poll() is None:
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/PID", str(pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
                    else:
                        self.proc.kill()
                    try:
                        self.proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
            self.proc = None

        for fh_attr in ("_stdout_file", "_stderr_file"):
            fh = getattr(self, fh_attr)
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass
                setattr(self, fh_attr, None)

        if remove_data and self.owns_data_dir and self.data_dir.exists():
            _rmtree_with_retry(self.data_dir)

    def restart(self, extra_env: dict[str, str | None] | None = None) -> "EcoWingsServer":
        if extra_env is not None:
            self.extra_env.update(extra_env)
        self.stop(remove_data=False)
        return self.start()

    def client(self, auth_mode: str = "cookie") -> "EcoWingsClient":
        return EcoWingsClient(self.base_url, auth_mode=auth_mode)

    def __enter__(self) -> "EcoWingsServer":
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop(remove_data=True)


class EcoWingsClient:
    """Opaque-box UTF-8 HTTP client supporting CookieJar and X-EcoWings-Token modes."""

    def __init__(self, base_url: str, auth_mode: str = "cookie") -> None:
        if auth_mode not in ("cookie", "header", "both"):
            raise ValueError(f"Unsupported auth_mode: {auth_mode}")
        self.base_url = base_url.rstrip("/")
        self.auth_mode = auth_mode
        self.jar = http.cookiejar.CookieJar()
        self._cookie_opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            _NoRedirectHandler(),
        )
        self._cookieless_opener = urllib.request.build_opener(_NoRedirectHandler())
        self.token: str | None = None
        self.last_set_cookies: list[str] = []

    def clear_auth(self) -> None:
        self.jar.clear()
        self.token = None

    def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> HttpResponse:
        if path.startswith("http://") or path.startswith("https://"):
            url = path
        else:
            if not path.startswith("/"):
                path = "/" + path
            url = f"{self.base_url}{path}"

        req_headers: dict[str, str] = {}
        if headers:
            req_headers.update(headers)

        data: bytes | None = None
        if body is not None:
            if isinstance(body, (dict, list)):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
            elif isinstance(body, str):
                data = body.encode("utf-8")
                req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
            elif isinstance(body, (bytes, bytearray)):
                data = bytes(body)
            else:
                raise TypeError(f"Unsupported body type: {type(body)!r}")

        if self.token and self.auth_mode in ("header", "both"):
            req_headers.setdefault("X-EcoWings-Token", self.token)

        opener = self._cookieless_opener if self.auth_mode == "header" else self._cookie_opener
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method.upper())

        raw_headers: dict[str, str] = {}
        set_cookies: list[str] = []
        status = 0
        raw_bytes = b""

        try:
            with opener.open(req, timeout=timeout) as resp:
                status = int(resp.status)
                raw_bytes = resp.read()
                for k, v in resp.headers.items():
                    raw_headers[k] = v
                if hasattr(resp.headers, "get_all"):
                    set_cookies = resp.headers.get_all("Set-Cookie") or []
        except urllib.error.HTTPError as err:
            status = int(err.code)
            raw_bytes = err.read()
            for k, v in err.headers.items():
                raw_headers[k] = v
            if hasattr(err.headers, "get_all"):
                set_cookies = err.headers.get_all("Set-Cookie") or []

        self.last_set_cookies = list(set_cookies)
        text = raw_bytes.decode("utf-8", errors="strict") if raw_bytes else ""
        parsed_json: Any = None
        if text:
            content_type = ""
            for k, v in raw_headers.items():
                if k.lower() == "content-type":
                    content_type = v.lower()
                    break
            if "json" in content_type or text.lstrip().startswith(("{", "[")):
                try:
                    parsed_json = json.loads(text)
                except json.JSONDecodeError:
                    parsed_json = None

        return HttpResponse(
            status=status,
            headers=raw_headers,
            raw=raw_bytes,
            text=text,
            json=parsed_json,
        )

    def get(self, path: str, headers: dict[str, str] | None = None, timeout: float = 10.0) -> HttpResponse:
        return self.request("GET", path, headers=headers, timeout=timeout)

    def post(
        self,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> HttpResponse:
        return self.request("POST", path, body=body, headers=headers, timeout=timeout)

    def patch(
        self,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> HttpResponse:
        return self.request("PATCH", path, body=body, headers=headers, timeout=timeout)

    def put(
        self,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> HttpResponse:
        return self.request("PUT", path, body=body, headers=headers, timeout=timeout)

    def delete(
        self,
        path: str,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> HttpResponse:
        return self.request("DELETE", path, headers=headers, timeout=timeout)

    def login(self, email: str, password: str) -> HttpResponse:
        resp = self.post("/api/auth/login", {"email": email, "password": password})
        if resp.status == 200 and isinstance(resp.json, dict):
            self.token = resp.json.get("token")
        return resp

    def login_preset(self, role_key: str) -> HttpResponse:
        creds = PRESETS[role_key]
        return self.login(creds["email"], creds["password"])

    def logout(self) -> HttpResponse:
        resp = self.post("/api/auth/logout", {})
        self.token = None
        return resp

    def me(self) -> HttpResponse:
        return self.get("/api/auth/me")


class _DaemonThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False


class MockSensorServer:
    """Configurable local HTTP server simulating a remote IoT / DB sensor endpoint."""

    def __init__(
        self,
        payload: dict[str, Any] | None = None,
        status: int = 200,
        raw_body: bytes | None = None,
        delay: float = 0.0,
    ) -> None:
        self.payload = payload or {
            "nitrogen": 265,
            "phosphorus": 18,
            "potassium": 195,
            "ph": 6.7,
            "ec": 0.48,
            "moisture": 54,
            "humidity": 61,
            "temperature": 27.5,
            "soilType": "Alluvial",
            "capturedAt": "2026-12-12T10:00:00Z",
        }
        self.status = status
        self.raw_body = raw_body
        self.delay = float(delay)
        self.request_count = 0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/sensor"

    def set_response(
        self,
        payload: dict[str, Any] | None = None,
        status: int = 200,
        raw_body: bytes | None = None,
        delay: float | None = None,
    ) -> None:
        if payload is not None:
            self.payload = payload
        self.status = status
        self.raw_body = raw_body
        if delay is not None:
            self.delay = float(delay)

    def start(self) -> "MockSensorServer":
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parent.request_count += 1
                if parent.delay > 0:
                    time.sleep(parent.delay)
                if parent.raw_body is not None:
                    body = parent.raw_body
                else:
                    body = json.dumps(parent.payload, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(parent.status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    return

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = _DaemonThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def __enter__(self) -> "MockSensorServer":
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()


class HtmlExtractor(HTMLParser):
    """Extracts links, stylesheets, scripts, meta tags, forms, and visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stylesheets: list[str] = []
        self.scripts: list[str] = []
        self.links: list[str] = []
        self.meta_charset: str | None = None
        self.has_viewport_meta: bool = False
        self.fields: list[dict[str, str]] = []
        self.options: list[str] = []
        self._ignored_depth = 0
        self._text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t in ("script", "style"):
            self._ignored_depth += 1

        if t == "meta":
            if "charset" in attr_map:
                self.meta_charset = attr_map["charset"].lower()
            if attr_map.get("name", "").lower() == "viewport":
                self.has_viewport_meta = True
        elif t == "link":
            rel = attr_map.get("rel", "").lower().split()
            href = attr_map.get("href", "").strip()
            if "stylesheet" in rel and href:
                self.stylesheets.append(href)
        elif t == "script":
            src = attr_map.get("src", "").strip()
            if src:
                self.scripts.append(src)
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self.links.append(href)
        elif t in ("input", "select", "textarea"):
            self.fields.append(
                {
                    "tag": t,
                    "name": attr_map.get("name", ""),
                    "id": attr_map.get("id", ""),
                    "type": attr_map.get("type", ""),
                }
            )
        elif t == "option":
            val = attr_map.get("value", "")
            if val:
                self.options.append(val)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style") and self._ignored_depth > 0:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._ignored_depth == 0:
            stripped = data.strip()
            if stripped:
                self._text_parts.append(stripped)

    @property
    def visible_text(self) -> str:
        return " ".join(self._text_parts)


def parse_html(html: str) -> HtmlExtractor:
    parser = HtmlExtractor()
    parser.feed(html)
    parser.close()
    return parser


def read_json_mirror_raw(data_dir: Path, db_name: str) -> str:
    json_path = Path(data_dir) / f"{db_name}.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"JSON mirror missing: {json_path}")
    return json_path.read_text(encoding="utf-8", errors="strict")


def read_json_mirror(data_dir: Path, db_name: str) -> Any:
    return json.loads(read_json_mirror_raw(data_dir, db_name))


def extract_json_records(data: Any, preferred_keys: tuple[str, ...] = ()) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in preferred_keys:
            val = data.get(key)
            if isinstance(val, list):
                return val
        for val in data.values():
            if isinstance(val, list):
                return val
    return []


def inspect_sqlite_db(data_dir: Path, db_name: str) -> dict[str, Any]:
    db_path = Path(data_dir) / f"{db_name}.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"SQLite DB missing: {db_path}")
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
        journal_mode = str(jm_row[0]).lower() if jm_row else ""
        table_rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
        ).fetchall()
        tables: dict[str, list[dict[str, Any]]] = {}
        for row in table_rows:
            tname = str(row["name"])
            records = conn.execute(f'SELECT * FROM "{tname}"').fetchall()
            tables[tname] = [dict(r) for r in records]
        return {
            "path": str(db_path),
            "journal_mode": journal_mode,
            "tables": tables,
        }
    finally:
        conn.close()


def assert_db_isolation(
    data_dir: Path,
    booking_ids: tuple[str, ...] = (),
    soil_record_ids: tuple[str, ...] = (),
    forum_markers: tuple[str, ...] = (),
) -> None:
    """Verify 3 physically separate DB/JSON files and zero cross-domain leakage."""
    data_dir = Path(data_dir)
    expected = ("bookings", "soil_analytics", "forum")
    raw_mirrors: dict[str, str] = {}

    for name in expected:
        db_file = data_dir / f"{name}.db"
        json_file = data_dir / f"{name}.json"
        if not db_file.is_file():
            raise AssertionError(f"Expected SQLite file missing: {db_file}")
        if not json_file.is_file():
            raise AssertionError(f"Expected JSON mirror missing: {json_file}")
        raw_mirrors[name] = read_json_mirror_raw(data_dir, name)
        json.loads(raw_mirrors[name])

    bookings_info = inspect_sqlite_db(data_dir, "bookings")
    soil_info = inspect_sqlite_db(data_dir, "soil_analytics")
    forum_info = inspect_sqlite_db(data_dir, "forum")

    bookings_dump = json.dumps(bookings_info["tables"], ensure_ascii=False)
    soil_dump = json.dumps(soil_info["tables"], ensure_ascii=False)
    forum_dump = json.dumps(forum_info["tables"], ensure_ascii=False)

    for bid in booking_ids:
        if bid in raw_mirrors["soil_analytics"] or bid in soil_dump:
            raise AssertionError(f"Booking ID {bid} leaked into soil_analytics")
        if bid in raw_mirrors["forum"] or bid in forum_dump:
            raise AssertionError(f"Booking ID {bid} leaked into forum")

    for sid in soil_record_ids:
        if sid in raw_mirrors["bookings"] or sid in bookings_dump:
            raise AssertionError(f"Soil record ID {sid} leaked into bookings")
        if sid in raw_mirrors["forum"] or sid in forum_dump:
            raise AssertionError(f"Soil record ID {sid} leaked into forum")

    for marker in forum_markers:
        if marker in raw_mirrors["bookings"] or marker in bookings_dump:
            raise AssertionError(f"Forum marker {marker!r} leaked into bookings")
        if marker in raw_mirrors["soil_analytics"] or marker in soil_dump:
            raise AssertionError(f"Forum marker {marker!r} leaked into soil_analytics")

    if "EW-BK-" in raw_mirrors["soil_analytics"] or "EW-BK-" in raw_mirrors["forum"]:
        raise AssertionError("Booking ID prefix EW-BK- found outside bookings DB")
    if "EW-SH-" in raw_mirrors["bookings"] or "EW-SH-" in raw_mirrors["forum"]:
        raise AssertionError("Soil record prefix EW-SH- found outside soil_analytics DB")


def pick_soil_type_id(metadata: dict[str, Any], preferred: str = "Alluvial") -> str:
    soil_types = metadata.get("soilTypes") or []
    pref_l = preferred.lower()
    for item in soil_types:
        if isinstance(item, dict):
            candidates = [str(item.get("id", "")), str(item.get("name", "")), str(item.get("label", ""))]
            if any(pref_l in c.lower() for c in candidates if c):
                return str(item.get("id") or item.get("name"))
        elif pref_l in str(item).lower():
            return str(item)
    first = soil_types[0]
    if isinstance(first, dict):
        return str(first.get("id") or first.get("name"))
    return str(first)


def pick_crop_id(metadata: dict[str, Any], preferred: str = "Wheat") -> str:
    crops = metadata.get("crops") or []
    pref_l = preferred.lower()
    for item in crops:
        if isinstance(item, dict):
            candidates = [str(item.get("id", "")), str(item.get("name", "")), str(item.get("label", ""))]
            if any(pref_l in c.lower() for c in candidates if c):
                return str(item.get("id") or item.get("name"))
        elif pref_l in str(item).lower():
            return str(item)
    first = crops[0]
    if isinstance(first, dict):
        return str(first.get("id") or first.get("name"))
    return str(first)


def make_booking_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "fullName": "Harpreet Singh",
        "phone": "9876543210",
        "email": "harpreet@example.in",
        "state": "Punjab",
        "district": "Ludhiana",
        "village": "Jagraon",
        "pincode": "142026",
        "coordinates": "30.78,75.47",
        "landAreaAcres": 3.5,
        "serviceType": "soil_testing",
        "preferredDate": (datetime.now(timezone.utc).date() + timedelta(days=5)).isoformat(),
        "targetCrop": "Wheat",
        "notes": "Morning visit preferred",
    }
    payload.update(overrides)
    return payload


def make_soil_payload(metadata: dict[str, Any] | None = None, **overrides: Any) -> dict[str, Any]:
    soil_type = "Alluvial"
    crop = "Wheat"
    if metadata:
        soil_type = pick_soil_type_id(metadata, str(overrides.get("soilType", "Alluvial")))
        crop = pick_crop_id(metadata, str(overrides.get("targetCrop", "Wheat")))

    payload: dict[str, Any] = {
        "mode": "manual",
        "soilType": soil_type,
        "area": 2.0,
        "areaUnit": "acres",
        "targetCrop": crop,
        "nitrogen": 220,
        "phosphorus": 16,
        "potassium": 150,
        "ph": 6.8,
        "ec": 0.45,
        "moisture": 55,
        "humidity": 60,
        "temperature": 26,
    }
    payload.update(overrides)
    return payload
