"""Single-command startup entrypoint for the EcoWings prototype application."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import HOST, get_data_dir, get_port  # noqa: E402
from backend.db import init_all_dbs, seed_all_dbs  # noqa: E402
from backend.server import EcoWingsHTTPServer, EcoWingsRequestHandler  # noqa: E402


def create_server(host: str = HOST, port: int | None = None) -> EcoWingsHTTPServer:
    """Initialize databases, seed bilingual forum threads, and bind HTTP server."""
    actual_port = get_port() if port is None else port
    init_all_dbs()
    seed_all_dbs()
    return EcoWingsHTTPServer((host, actual_port), EcoWingsRequestHandler)


def main() -> None:
    """Run the EcoWings web application server until interrupted."""
    server = create_server()
    print(
        f"EcoWings server running at http://{HOST}:{server.server_port} "
        f"(data: {get_data_dir()})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down EcoWings server...", flush=True)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
