"""Structured JSON-lines logging with secret scrubbing."""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


def scrub(text: str) -> str:
    return _SECRET.sub("sk-ant-***", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "component": record.name,
            "msg": scrub(record.getMessage()),
        }
        for key in ("job_id", "engine", "duration_ms", "rtf"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = scrub(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


class _DropProactorResets(logging.Filter):
    """Windows' asyncio logs a full traceback whenever a client drops a connection it was about to close
    (``_ProactorBasePipeTransport._call_connection_lost`` → ConnectionResetError 10054). It is harmless and was 156 of
    the 157 errors in a real backend.log, hiding the ones that matter."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        return not (isinstance(exc, ConnectionResetError) and "_call_connection_lost" in record.getMessage())


def setup_logging(log_dir: Path, level: str = "INFO") -> None:
    aio_log = logging.getLogger("asyncio")
    if not any(isinstance(f, _DropProactorResets) for f in aio_log.filters):
        aio_log.addFilter(_DropProactorResets())
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)
    fh = RotatingFileHandler(log_dir / "backend.log", maxBytes=10_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(JsonFormatter())
    root.addHandler(fh)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(JsonFormatter())
    root.addHandler(sh)
