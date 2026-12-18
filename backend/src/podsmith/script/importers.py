"""Import TXT/MD/DOCX into the Podsmith script format (MASTER_PROMPT §8.3)."""

from __future__ import annotations

import io
import re

from .format import ParseResult, parse


def from_markdown(text: str) -> str:
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if s.startswith("#"):
            out.append(s)
            continue
        s = re.sub(r"^[-*+]\s+", "", s)
        s = re.sub(r"^\*\*([^*]+)\*\*\s*:", r"\1:", s)  # **NAME**: text
        s = re.sub(r"^\*\*([^*:]+):\*\*", r"\1:", s)  # **NAME:** text
        s = re.sub(r"(\*\*|__)(.+?)\1", r"\2", s)
        s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", s)
        out.append(s)
    return "\n".join(out)


def from_docx(data: bytes) -> str:
    import docx

    doc = docx.Document(io.BytesIO(data))
    lines = []
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name if p.style is not None else "").lower()
        if style.startswith("heading") or style == "title":
            lines.append(f"# {text}")
        else:
            lines.append(text)
    return "\n".join(lines)


def decode_text(data: bytes) -> str:
    """Text file bytes to str. Notepad saves UTF-8, "Unicode" (UTF-16 with a BOM) or "ANSI" (Windows-1252); decoding
    everything as UTF-8 turned the last two into garbage or replaced every curly quote and dash with '�'."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def to_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".docx"):
        return from_docx(data)
    text = decode_text(data)
    if name.endswith((".md", ".markdown")):
        return from_markdown(text)
    return text


def parse_any(filename: str | None, content: str | bytes) -> ParseResult:
    if isinstance(content, bytes):
        return parse(to_text(filename or "script.txt", content))
    if filename and filename.lower().endswith((".md", ".markdown")):
        return parse(from_markdown(content))
    return parse(content)


def to_docx(text: str, title: str) -> bytes:
    import docx

    doc = docx.Document()
    doc.add_heading(title, level=1)
    for line in text.splitlines():
        if line.startswith("# "):
            doc.add_heading(line[2:].removeprefix("Chapter: "), level=2)
        elif line.strip():
            doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
