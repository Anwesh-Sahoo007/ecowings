"""Milestone 2 landing page tests: R1 sections, design tokens, ribbons, routing, and isolation."""

from __future__ import annotations

import http.client
import json
import os
import re
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path

from app import create_server
from backend import config


class _LandingHTMLParser(HTMLParser):
    """Extracts structural metadata, links, scripts, IDs, classes, and visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.meta_tags: list[dict[str, str]] = []
        self.stylesheets: list[str] = []
        self.scripts: list[str] = []
        self.links: list[str] = []
        self.ids: set[str] = set()
        self.classes: set[str] = set()
        self.buttons_with_role_modal: int = 0
        self.h1_count: int = 0
        self.text_chunks: list[str] = []
        self._skip_depth: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        tag_lower = tag.lower()

        if tag_lower == "html":
            self.html_lang = attr_map.get("lang")
        elif tag_lower == "meta":
            self.meta_tags.append(attr_map)
        elif tag_lower == "link":
            rel = attr_map.get("rel", "").lower()
            href = attr_map.get("href", "")
            if "stylesheet" in rel.split() and href:
                self.stylesheets.append(href)
        elif tag_lower == "script":
            src = attr_map.get("src", "")
            if src:
                self.scripts.append(src)
            self._skip_depth += 1
        elif tag_lower == "style":
            self._skip_depth += 1
        elif tag_lower == "a":
            href = attr_map.get("href", "")
            if href:
                self.links.append(href)
        elif tag_lower == "h1":
            self.h1_count += 1
        elif tag_lower == "button":
            if "data-open-role-modal" in attr_map:
                self.buttons_with_role_modal += 1

        if "id" in attr_map and attr_map["id"]:
            self.ids.add(attr_map["id"])
        if "class" in attr_map and attr_map["class"]:
            for cls in attr_map["class"].split():
                self.classes.add(cls)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self.text_chunks.append(stripped)

    @property
    def visible_text(self) -> str:
        return " ".join(self.text_chunks)


class EcoWingsLandingTests(unittest.TestCase):
    """Comprehensive verification for EcoWings Milestone 2 (R1 Landing Page)."""

    def setUp(self) -> None:
        self._orig_env = {
            "ECOWINGS_DATA_DIR": os.environ.get("ECOWINGS_DATA_DIR"),
            "ECOWINGS_PORT": os.environ.get("ECOWINGS_PORT"),
            "ECOWINGS_AUTH_SECRET": os.environ.get("ECOWINGS_AUTH_SECRET"),
            "ECOWINGS_SENSOR_URL": os.environ.get("ECOWINGS_SENSOR_URL"),
        }
        self._temp_dir = tempfile.TemporaryDirectory(prefix="ecowings_m2_test_")
        self.temp_data_dir = Path(self._temp_dir.name) / "data"
        os.environ["ECOWINGS_DATA_DIR"] = str(self.temp_data_dir)
        os.environ.pop("ECOWINGS_AUTH_SECRET", None)
        self._default_data_existed_before = (config.BASE_DIR / "data").exists()

        self.server = create_server(port=0)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

        for key, prev in self._orig_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        self._temp_dir.cleanup()

        if not self._default_data_existed_before:
            self.assertFalse((config.BASE_DIR / "data").exists())

    def _request(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection(config.HOST, self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def test_landing_routes_and_static_assets_utf8(self) -> None:
        # 1. / and /index.html parity & strict UTF-8
        st_root, hdrs_root, raw_root = self._request("GET", "/")
        st_idx, hdrs_idx, raw_idx = self._request("GET", "/index.html")
        self.assertEqual(st_root, 200)
        self.assertEqual(st_idx, 200)
        self.assertIn("text/html", hdrs_root.get("content-type", "").lower())
        self.assertIn("charset=utf-8", hdrs_root.get("content-type", "").lower())
        self.assertIn("text/html", hdrs_idx.get("content-type", "").lower())
        self.assertIn("charset=utf-8", hdrs_idx.get("content-type", "").lower())

        html_root = raw_root.decode("utf-8", errors="strict")
        html_idx = raw_idx.decode("utf-8", errors="strict")
        self.assertNotIn("\ufffd", html_root)
        self.assertEqual(html_root, html_idx)
        self.assertIn("हिंदी", html_root)

        # Query string and wildcard Accept header
        st_qs, _, raw_qs = self._request("GET", "/?utm_source=test")
        self.assertEqual(st_qs, 200)
        self.assertEqual(raw_qs.decode("utf-8"), html_root)

        st_wild, _, _ = self._request("GET", "/", headers={"Accept": "*/*"})
        self.assertEqual(st_wild, 200)

        # 2. CSS & JS assets
        for css_path in ("/css/styles.css", "/css/landing.css"):
            st_css, hdrs_css, raw_css = self._request("GET", css_path)
            self.assertEqual(st_css, 200)
            self.assertIn("text/css", hdrs_css.get("content-type", "").lower())
            self.assertIn("charset=utf-8", hdrs_css.get("content-type", "").lower())
            self.assertGreater(len(raw_css.decode("utf-8").strip()), 50)

        st_js, hdrs_js, raw_js = self._request("GET", "/js/common.js")
        self.assertEqual(st_js, 200)
        self.assertIn("application/javascript", hdrs_js.get("content-type", "").lower())
        self.assertIn("charset=utf-8", hdrs_js.get("content-type", "").lower())
        self.assertIn("openAuthModal", raw_js.decode("utf-8"))

        # 3. /api/health & auth presets
        st_health, hdrs_health, raw_health = self._request("GET", "/api/health")
        self.assertEqual(st_health, 200)
        self.assertIn("charset=utf-8", hdrs_health.get("content-type", "").lower())
        self.assertEqual(
            json.loads(raw_health.decode("utf-8")),
            {"status": "ok", "databases": ["bookings", "soil_analytics", "forum"]},
        )

    def test_landing_html_structure_meta_and_assets(self) -> None:
        status, _, raw = self._request("GET", "/")
        self.assertEqual(status, 200)
        html_text = raw.decode("utf-8")

        parser = _LandingHTMLParser()
        parser.feed(html_text)

        self.assertEqual(parser.html_lang, "en")
        self.assertEqual(parser.h1_count, 1)

        has_charset = any(
            m.get("charset", "").lower() == "utf-8" for m in parser.meta_tags
        )
        has_viewport = any(
            m.get("name", "").lower() == "viewport" and "width=device-width" in m.get("content", "").lower()
            for m in parser.meta_tags
        )
        self.assertTrue(has_charset, "Missing <meta charset='utf-8'>")
        self.assertTrue(has_viewport, "Missing <meta name='viewport'>")

        # Root-relative CSS cascade order and JS
        self.assertEqual(parser.stylesheets, ["/css/styles.css", "/css/landing.css"])
        self.assertIn("/js/common.js", parser.scripts)

        # Shared navbar mount, main landmark, footer
        self.assertIn("ew-navbar", parser.ids)
        self.assertIn("main-content", parser.ids)
        self.assertIn("ew-footer", parser.classes)
        self.assertIn("ew-landing-role-status", parser.ids)

        # Zero placeholder or error tokens
        visible = parser.visible_text
        for forbidden in ("undefined", "NaN", "Traceback", "TODO", "Lorem ipsum"):
            self.assertNotIn(forbidden, visible)
            self.assertNotIn(forbidden, html_text)

    def test_all_seven_r1_sections_and_vision_alignment(self) -> None:
        status, _, raw = self._request("GET", "/")
        self.assertEqual(status, 200)
        html_text = raw.decode("utf-8")

        parser = _LandingHTMLParser()
        parser.feed(html_text)
        visible_lower = parser.visible_text.lower()

        self.assertGreater(len(visible_lower), 400)

        # All 7 R1 section anchors present
        for section_id in (
            "hero",
            "vision-mission",
            "what-is-ecowings",
            "who-it-helps",
            "problems-solved",
            "services-solutions",
            "why-join",
        ):
            self.assertIn(section_id, parser.ids, f"Missing R1 section #{section_id}")

        # Content alignment checks across all 7 R1 topics
        self.assertIn("ecowings", visible_lower)
        self.assertIn("sustainable indian agriculture", visible_lower)
        self.assertIn("vision", visible_lower)
        self.assertIn("mission", visible_lower)
        self.assertIn("digital agronomy companion", visible_lower)

        # Stakeholders (Farmers, Experts, Mentors, Admins/CRM)
        for token in ("farmer", "expert", "mentor", "admin", "crm"):
            self.assertIn(token, visible_lower)

        # Problems solved
        self.assertTrue("fertilizer" in visible_lower or "soil degradation" in visible_lower)
        self.assertTrue("peer" in visible_lower or "coordination" in visible_lower)
        self.assertTrue("manual spraying" in visible_lower and ("labour" in visible_lower or "labor" in visible_lower))

        # Services & solutions + why join
        self.assertIn("forum", visible_lower)
        self.assertIn("soil", visible_lower)
        self.assertIn("drone", visible_lower)
        self.assertIn("machinery", visible_lower)
        self.assertIn("join", visible_lower)
        self.assertIn("movement", visible_lower)

        # Cross-check alignment with VISION_AND_MISSION.md
        vision_path = config.BASE_DIR / "VISION_AND_MISSION.md"
        self.assertTrue(vision_path.is_file())
        vision_doc = vision_path.read_text(encoding="utf-8").lower()
        for shared_concept in (
            "vision",
            "mission",
            "digital agronomy companion",
            "fertilizer",
            "drone",
            "machinery",
            "farmer",
            "admin",
            "crm",
        ):
            self.assertIn(shared_concept, vision_doc)
            self.assertIn(shared_concept, visible_lower)

    def test_ctas_and_role_switcher_hooks(self) -> None:
        status, _, raw = self._request("GET", "/")
        self.assertEqual(status, 200)
        html_text = raw.decode("utf-8")

        parser = _LandingHTMLParser()
        parser.feed(html_text)

        normalized_links = {href.rstrip("/") or "/" for href in parser.links}
        for required_route in ("/forum", "/soil-dashboard", "/booking"):
            self.assertIn(
                required_route,
                normalized_links,
                f"Missing CTA link to {required_route}",
            )

        # Multiple role-switcher triggers + common.js openAuthModal hook
        self.assertGreaterEqual(parser.buttons_with_role_modal, 2)
        self.assertIn("ew-hero-role-btn", parser.ids)
        self.assertIn("window.EcoWings.openAuthModal", html_text)
        self.assertIn("window.EcoWings.onAuthChange", html_text)

        # Verify common.js exposes #ew-open-auth-modal and openAuthModal
        _, _, raw_js = self._request("GET", "/js/common.js")
        js_text = raw_js.decode("utf-8")
        self.assertIn("ew-open-auth-modal", js_text)
        self.assertIn("openAuthModal", js_text)

    def test_palette_semitransparent_ribbons_and_responsive_css(self) -> None:
        _, _, raw_styles = self._request("GET", "/css/styles.css")
        _, _, raw_landing = self._request("GET", "/css/landing.css")
        _, _, raw_html = self._request("GET", "/")

        styles_css = raw_styles.decode("utf-8")
        landing_css = raw_landing.decode("utf-8")
        html_text = raw_html.decode("utf-8")

        # White primary + green secondary tokens in styles.css
        for token in ("#ffffff", "#f6faf7", "#14532d", "#1b7a43", "#22c55e"):
            self.assertIn(token, styles_css.lower())

        # landing.css must not redefine :root and should use .ew-landing- selectors
        landing_css_no_comments = re.sub(r"/\*.*?\*/", "", landing_css, flags=re.S)
        self.assertNotIn(":root", landing_css_no_comments)
        self.assertIn(".ew-landing-hero", landing_css)
        self.assertIn(".ew-landing-ribbon-layer", landing_css)
        self.assertIn("pointer-events: none", landing_css)
        self.assertIn("isolation: isolate", landing_css)

        # Semi-transparent rgba(..., a) with 0 < a < 1 in BOTH stylesheets
        rgba_pattern = re.compile(
            r"rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*(0?\.\d+|1(?:\.0+)?|0)\s*\)"
        )
        for label, css_text in (("styles.css", styles_css), ("landing.css", landing_css)):
            alphas = [float(m.group(1)) for m in rgba_pattern.finditer(css_text)]
            translucent = [a for a in alphas if 0.0 < a < 1.0]
            self.assertGreater(
                len(translucent),
                0,
                f"Expected translucent rgba(..., a) ribbons in {label}",
            )

        # Index HTML references shared and landing ribbon classes
        parser = _LandingHTMLParser()
        parser.feed(html_text)
        self.assertIn("ew-ribbon", parser.classes)
        self.assertIn("ew-ribbon-band", parser.classes)
        self.assertIn("ew-landing-ribbon-layer", parser.classes)

        # Responsive breakpoints & reduced-motion support
        self.assertIn("@media", styles_css)
        for bp in ("1024px", "768px", "480px", "prefers-reduced-motion"):
            self.assertIn(bp, landing_css)

    def test_clean_workspace_no_default_data_created(self) -> None:
        # Exercise multiple requests and ensure workspace ./data and ./.agents do not exist
        for path in ("/", "/index.html", "/css/landing.css", "/api/health"):
            st, _, _ = self._request("GET", path)
            self.assertEqual(st, 200)
        if not self._default_data_existed_before:
            self.assertFalse((config.BASE_DIR / "data").exists())
        self.assertFalse((config.BASE_DIR / ".agents").exists())


if __name__ == "__main__":
    unittest.main()
