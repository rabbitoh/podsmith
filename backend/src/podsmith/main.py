"""Backend entrypoint: `podsmith-backend` (launched by Electron main or scripts/dev.ps1)."""

from __future__ import annotations

import os
import socket
import sys

import uvicorn

from .config import Config
from .util.logging import setup_logging


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> None:
    cfg = Config.from_env()
    cfg.ensure_dirs()
    setup_logging(cfg.data_dir / "logs", cfg.log_level)
    if not cfg.port:
        cfg.port = _free_port()

    from .app import create_app

    app = create_app(cfg)
    # Electron main reads this line to learn the port.
    print(f"PODSMITH_BACKEND_READY port={cfg.port}", flush=True)
    os.environ["PODSMITH_TOKEN"] = cfg.token
    uvicorn.run(app, host="127.0.0.1", port=cfg.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    sys.exit(main())
