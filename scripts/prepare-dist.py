"""Prepare packaging inputs: bundle uv.exe, generate the app icon, and write the third-party licence report.

Run with any Python 3.10+:  python scripts/prepare-dist.py
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "apps" / "desktop" / "build"
UV_VERSION = "0.13.5"


def bundle_uv() -> None:
    uv = shutil.which("uv")
    if not uv:
        raise SystemExit("uv not found on PATH")
    out = subprocess.run([uv, "--version"], capture_output=True, text=True, check=False).stdout.strip()
    if UV_VERSION not in out:
        print(f"warning: bundling {out}, expected uv {UV_VERSION}")
    dst = BUILD / "uv"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(uv, dst / "uv.exe")
    print(f"bundled {out}")


def _png(width: int, height: int, pixels: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in pixels)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def make_icon(size: int = 256) -> None:
    """Amber rounded square with five dark 'waveform' bars (matches the in-app logo)."""
    amber = (0xF5, 0xA5, 0x24, 255)
    dark = (0x1A, 0x12, 0x03, 255)
    radius = size * 0.22
    bars = [(0.275, 0.35, 0.65), (0.4, 0.25, 0.75), (0.525, 0.4, 0.6), (0.65, 0.3, 0.7), (0.775, 0.45, 0.55)]
    bar_w = size * 0.07
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            cx = min(max(x, radius), size - 1 - radius)
            cy = min(max(y, radius), size - 1 - radius)
            inside = (x - cx) ** 2 + (y - cy) ** 2 <= radius**2
            px = (0, 0, 0, 0)
            if inside:
                px = amber
                for bx, y0, y1 in bars:
                    if abs(x - bx * size) <= bar_w / 2 and y0 * size <= y <= y1 * size:
                        px = dark
            row += bytes(px)
        rows.append(bytes(row))
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / "icon.png").write_bytes(_png(size, size, rows))
    print("icon written")


def licence_report() -> None:
    lines = ["Podsmith — third-party software licences", "=" * 44, ""]
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    desktop = json.loads((ROOT / "apps" / "desktop" / "package.json").read_text(encoding="utf-8"))
    lines.append("JavaScript (bundled runtime dependencies):")
    for name in sorted(desktop.get("dependencies", {})):
        meta = lock["packages"].get(f"node_modules/{name}", {})
        lines.append(f"  {name} {meta.get('version', '')} — {meta.get('license', 'see package')}")
    lines.append("")
    for proj in ["backend", "engines/qwen3", "engines/voxcpm2", "engines/chatterbox", "engines/tools", "engines/moss_ttsd",
                 "engines/maya1"]:
        site = ROOT / proj / ".venv" / "Lib" / "site-packages"
        if not site.exists():
            continue
        lines.append(f"Python — {proj} (installed at first run from PyPI / PyTorch index):")
        for dist in sorted(site.glob("*.dist-info")):
            meta = (dist / "METADATA").read_text(encoding="utf-8", errors="replace") if (dist / "METADATA").exists() else ""
            name = version = lic = ""
            for ln in meta.splitlines():
                if ln.startswith("Name: "):
                    name = ln[6:]
                elif ln.startswith("Version: "):
                    version = ln[9:]
                elif ln.startswith("License-Expression: "):
                    lic = ln[20:]
                elif ln.startswith("License: ") and not lic:
                    lic = ln[9:].splitlines()[0][:60]
                elif ln.startswith("Classifier: License ::") and not lic:
                    lic = ln.split("::")[-1].strip()
                if not ln:
                    break
            lines.append(f"  {name} {version} — {lic or 'see package'}")
        lines.append("")
    lines += ["Models (downloaded at first run, not bundled):",
              "  Qwen3-TTS 1.7B Base / VoiceDesign — Apache-2.0 (Alibaba Qwen)",
              "  VoxCPM2 — Apache-2.0 (OpenBMB)",
              "  Chatterbox / Chatterbox Turbo — MIT (Resemble AI); outputs carry the PerTh watermark",
              "  MOSS-TTSD v1.0 — Apache-2.0 (OpenMOSS) [experimental]",
              "  Maya1 — Apache-2.0 (Maya Research); SNAC 24 kHz codec — MIT (Hubert Siuzdak)",
              "  faster-whisper large-v3-turbo — MIT; Mel-Band RoFormer vocals (audio-separator); DeepFilterNet3 — MIT/Apache-2.0",
              "", "FFmpeg is used as an external executable (LGPL/GPL build by gyan.dev), installed separately."]
    out = BUILD / "licenses"
    out.mkdir(parents=True, exist_ok=True)
    (out / "THIRD_PARTY.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("licence report written")


if __name__ == "__main__":
    import sys

    if "--licenses" in sys.argv:  # npm run licenses: just the third-party report
        licence_report()
        print(BUILD / "licenses" / "THIRD_PARTY.txt")
    else:
        bundle_uv()
        make_icon()
        licence_report()
