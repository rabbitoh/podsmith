"""Source ingestion for the AI writer: URLs, PDF, DOCX, TXT/MD (MASTER_PROMPT §8.6)."""

from __future__ import annotations

import io
import re

import httpx

from ..errors import PodsmithError

USER_AGENT = "Podsmith/1.0 (+local desktop app)"
MAX_BYTES = 10 * 1024 * 1024


def estimate_tokens(text: str) -> int:
    return int(len(text) / 4) + 1


def fetch_url(url: str) -> tuple[str, str]:
    """Return (title, text) for a web article."""
    if not re.match(r"^https?://", url, re.I):
        raise PodsmithError("BAD_URL", "URL must start with http:// or https://", 400)
    try:
        with httpx.Client(follow_redirects=True, timeout=20, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(url)
    except httpx.HTTPError as e:
        raise PodsmithError("FETCH_FAILED", f"Could not fetch the page: {e}", 400) from e
    if resp.status_code >= 400:
        raise PodsmithError("FETCH_FAILED", f"The site returned HTTP {resp.status_code}", 400)
    if len(resp.content) > MAX_BYTES:
        raise PodsmithError("FETCH_TOO_LARGE", "Page is larger than 10 MB", 400)
    ctype = resp.headers.get("content-type", "")
    if "pdf" in ctype:
        return url.rsplit("/", 1)[-1] or url, pdf_text(resp.content)
    import trafilatura

    html = resp.text
    text = trafilatura.extract(html, include_comments=False, include_tables=True, favor_recall=True) or ""
    meta = trafilatura.extract_metadata(html)
    title = (meta.title if meta and meta.title else None) or url
    if len(text.strip()) < 200:
        raise PodsmithError("EXTRACT_FAILED", "Could not find article text on that page — paste the text manually instead.", 400)
    return title, text.strip()


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(p.extract_text() or "").strip() for p in reader.pages]
    text = "\n\n".join(p for p in pages if p)
    if len(text) < 50 and reader.pages:
        raise PodsmithError("PDF_NO_TEXT", "This PDF has no extractable text (it may be scanned). OCR it first or paste the text.", 400)
    return text


def docx_text(data: bytes) -> str:
    import docx

    doc = docx.Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


def file_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        return pdf_text(data)
    if name.endswith(".docx"):
        return docx_text(data)
    if name.endswith((".txt", ".md", ".markdown", ".csv", ".srt", ".vtt")):
        return data.decode("utf-8-sig", errors="replace")
    raise PodsmithError("UNSUPPORTED_FILE", "Supported sources: PDF, DOCX, TXT, MD", 400)
