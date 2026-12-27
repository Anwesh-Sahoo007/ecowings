"""Vercel Python serverless entrypoint for EcoWings."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend import db  # noqa: E402
from backend.server import EcoWingsRequestHandler  # noqa: E402

db.init_all_dbs()
db.seed_all_dbs()


class handler(EcoWingsRequestHandler):  # noqa: N801
    """Vercel serverless HTTP request handler delegating to EcoWingsRequestHandler."""

    pass
