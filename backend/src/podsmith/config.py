"""Runtime configuration resolved from environment variables (set by Electron main or .env in dev)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _default_data_dir() -> Path:
    if Path("D:/").exists():
        return Path("D:/Podsmith")
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Podsmith"


def repo_root() -> Path:
    """Directory containing backend/ and engines/ (repo root in dev, resources dir in prod)."""
    env = os.environ.get("PODSMITH_RESOURCES")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3]


@dataclass
class Config:
    data_dir: Path
    port: int
    token: str
    log_level: str = "INFO"
    vram_budget_mb: int = 14848
    ffmpeg: str | None = None
    ollama_host: str = "http://127.0.0.1:11434"
    anthropic_api_key: str | None = None
    unsloth_api_key: str | None = None
    resources: Path = field(default_factory=repo_root)
    envs_in_data_dir: bool = False
    uv_exe: str = "uv"

    models_dir_override: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "library.db"

    @property
    def models_dir(self) -> Path:
        p = self.models_dir_override or Path(os.environ.get("PODSMITH_MODELS_DIR") or self.data_dir / "models")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def engines_dir(self) -> Path:
        return self.resources / "engines"

    def sub(self, *parts: str) -> Path:
        p = self.data_dir.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @classmethod
    def from_env(cls) -> Config:
        data_dir = Path(os.environ.get("PODSMITH_DATA_DIR") or _default_data_dir())
        return cls(
            data_dir=data_dir,
            port=int(os.environ.get("PODSMITH_PORT") or 0),
            token=os.environ.get("PODSMITH_TOKEN") or secrets.token_urlsafe(32),
            log_level=os.environ.get("PODSMITH_LOG_LEVEL", "INFO"),
            vram_budget_mb=int(os.environ.get("PODSMITH_VRAM_BUDGET_MB") or 14848),
            ffmpeg=os.environ.get("PODSMITH_FFMPEG") or None,
            ollama_host=os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
            unsloth_api_key=os.environ.get("UNSLOTH_API_KEY") or None,
            envs_in_data_dir=os.environ.get("PODSMITH_ENVS_IN_DATA_DIR") == "1",
            uv_exe=os.environ.get("PODSMITH_UV") or "uv",
        )

    def ensure_dirs(self) -> None:
        for d in ("voices", "projects", "assets", "models/hf", "cache", "logs", "tmp"):
            self.sub(*d.split("/"))
