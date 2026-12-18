"""Characters for video sequences, shared by every video.

A character has a name, a short look description and a reference picture. Prompts name them as ``@Name``
(case-insensitive; names may have spaces, and the longest matching name wins):

* in a segment's prompt (LTX), the first ``@Name`` becomes ``Name (description)`` and later ones ``Name``, so the
  look is described the same way every time without retyping it;
* in a shot's picture prompt (Qwen Image), each named character with a picture is passed as a reference image and
  named after the scene as ``<imageK>``, used only for how they look, so the picture shows them in the scene as
  they look in their picture.

Prompts without ``@`` are left exactly as written, so segments made before characters existed stay up to date.
Pictures live in ``<data_dir>/characters/<id>/image.png``.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from ..db import database
from ..db.database import now_iso, row_to_dict
from ..errors import PodsmithError, not_found
from ..util.ids import new_id
from . import qwen

MAX_NAME = 40
_NAME_OK = re.compile(r"^\w[\w '.\-]*$")
# an @ starting a word that isn't (or is no longer) a character; not one inside a word, like an email address
_LEFTOVER_AT = re.compile(r"(?<!\w)@(?=\w)")


def folder(data_dir: Path, cid: str) -> Path:
    p = data_dir / "characters" / cid
    p.mkdir(parents=True, exist_ok=True)
    return p


def list_all() -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute("SELECT * FROM characters ORDER BY name COLLATE NOCASE").fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def get(cid: str) -> dict[str, Any]:
    with database.connect() as conn:
        d = row_to_dict(conn.execute("SELECT * FROM characters WHERE id=?", (cid,)).fetchone())
    if d is None:
        raise not_found("character", cid)
    return d


def image_of(ch: dict[str, Any]) -> Path | None:
    p = ch.get("image_path")
    return Path(p) if p and Path(p).exists() else None


def _clean_name(name: Any, cid: str | None) -> str:
    n = " ".join(str(name or "").split())
    if not n:
        raise PodsmithError("VALIDATION_ERROR", "Give the character a name", 422)
    if len(n) > MAX_NAME or not _NAME_OK.match(n):
        raise PodsmithError("VALIDATION_ERROR", f"A name is up to {MAX_NAME} letters, digits, spaces, dots, dashes or "
                            "apostrophes, starting with a letter or digit", 422)
    with database.connect() as conn:
        row = conn.execute("SELECT id FROM characters WHERE name=? COLLATE NOCASE", (n,)).fetchone()
    if row is not None and row["id"] != cid:
        raise PodsmithError("CHARACTER_EXISTS", f"There's already a character called {n}", 409)
    return n


def create(name: Any, description: str = "") -> dict[str, Any]:
    cid, now = new_id(), now_iso()
    n = _clean_name(name, None)
    with database.transaction() as conn:
        conn.execute("INSERT INTO characters(id, name, description, created_at, updated_at) VALUES (?,?,?,?,?)",
                     (cid, n, str(description or "").strip(), now, now))
    return get(cid)


def update(cid: str, patch: dict[str, Any]) -> dict[str, Any]:
    ch = get(cid)
    name = _clean_name(patch["name"], cid) if "name" in patch else ch["name"]
    desc = str(patch.get("description") or "").strip() if "description" in patch else ch["description"]
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET name=?, description=?, updated_at=? WHERE id=?", (name, desc, now_iso(), cid))
        if name != ch["name"]:  # follow the rename in every prompt that names them
            _rename_mentions(conn, ch["name"], name)
    return get(cid)


def _rename_mentions(conn: Any, old: str, new: str) -> None:
    others = [c["name"] for c in list_all() if c["name"].lower() != old.lower()]
    pat = _pattern([old, *others])
    assert pat is not None

    def swap(text: str) -> str:
        return pat.sub(lambda m: f"@{new}" if m.group(1).lower() == old.lower() else m.group(0), text)

    rows = conn.execute("SELECT id, prompt, picture_prompt FROM sequence_segments "
                        "WHERE prompt LIKE '%@%' OR picture_prompt LIKE '%@%'").fetchall()
    for r in rows:
        p, pp = swap(r["prompt"] or ""), swap(r["picture_prompt"] or "")
        if p != r["prompt"] or pp != r["picture_prompt"]:
            conn.execute("UPDATE sequence_segments SET prompt=?, picture_prompt=? WHERE id=?", (p, pp, r["id"]))
    for r in conn.execute("SELECT id, settings_json FROM sequences WHERE settings_json LIKE '%@%'").fetchall():
        conn.execute("UPDATE sequences SET settings_json=? WHERE id=?", (swap(r["settings_json"]), r["id"]))


def set_image(cid: str, path: Path | None) -> dict[str, Any]:
    ch = get(cid)
    old = ch.get("image_path")
    if old and (path is None or Path(old) != path):
        Path(old).unlink(missing_ok=True)
    with database.transaction() as conn:
        conn.execute("UPDATE characters SET image_path=?, updated_at=? WHERE id=?",
                     (str(path) if path else None, now_iso(), cid))
    return get(cid)


def delete(cid: str, data_dir: Path) -> None:
    get(cid)
    with database.transaction() as conn:
        conn.execute("DELETE FROM characters WHERE id=?", (cid,))
    shutil.rmtree(data_dir / "characters" / cid, ignore_errors=True)


def usage(cast: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Where each character is named: the videos (segment prompts, picture prompts or the style) and how many
    library pictures' prompts, by character id."""
    out: dict[str, dict[str, Any]] = {c["id"]: {"videos": [], "pictures": 0} for c in cast}
    if not cast:
        return out
    by_name = {c["name"].lower(): c["id"] for c in cast}

    def ids(text: str) -> set[str]:
        return {by_name[c["name"].lower()] for c in mentioned(text or "", cast)}

    seen: dict[str, set[str]] = {cid: set() for cid in out}
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT s.id AS sid, s.name, g.prompt AS text FROM sequence_segments g JOIN sequences s ON s.id = g.sequence_id "
            "WHERE g.prompt LIKE '%@%' UNION ALL "
            "SELECT s.id, s.name, g.picture_prompt FROM sequence_segments g JOIN sequences s ON s.id = g.sequence_id "
            "WHERE g.picture_prompt LIKE '%@%' UNION ALL "
            "SELECT id, name, settings_json FROM sequences WHERE settings_json LIKE '%@%'").fetchall()
        pictures = conn.execute("SELECT prompt FROM images WHERE prompt LIKE '%@%'").fetchall()
    for r in rows:
        for cid in ids(r["text"]):
            if r["sid"] not in seen[cid]:
                seen[cid].add(r["sid"])
                out[cid]["videos"].append({"id": r["sid"], "name": r["name"]})
    for r in pictures:
        for cid in ids(r["prompt"]):
            out[cid]["pictures"] += 1
    for u in out.values():
        u["videos"].sort(key=lambda v: v["name"].lower())
    return out


# ---- @Name in prompts --------------------------------------------------------------------------------------------


def _pattern(names: list[str]) -> re.Pattern[str] | None:
    if not names:
        return None
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    # not followed by a letter (@Tom isn't @Tomato) or by an apostrophe that continues the name (a character "O" isn't
    # @O'Neil), but a possessive counts: "@Bram's tent" names Bram, so his picture is used
    return re.compile(rf"@({alts})(?!\w)(?!['’](?![sS]\b)\w)", re.IGNORECASE)


def _by_name(cast: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {c["name"].lower(): c for c in cast}


def mentioned(text: str, cast: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The characters ``text`` names, in order of first mention."""
    pat = _pattern([c["name"] for c in cast])
    if pat is None or "@" not in text:
        return []
    by = _by_name(cast)
    out: list[dict[str, Any]] = []
    for m in pat.finditer(text):
        c = by[m.group(1).lower()]
        if c not in out:
            out.append(c)
    return out


def _described(c: dict[str, Any]) -> str:
    d = (c.get("description") or "").strip()
    return f"{c['name']} ({d})" if d else c["name"]


def expand(text: str, cast: list[dict[str, Any]], labels: dict[str, str] | None = None) -> str:
    """``@Name`` -> ``Name (description)`` the first time, ``Name`` after that. ``labels`` (lower-case name ->
    text) replaces the first mention instead, for characters introduced some other way."""
    if "@" not in text:
        return text
    pat = _pattern([c["name"] for c in cast])
    by, seen = _by_name(cast), set()
    labels = labels or {}

    def sub(m: re.Match[str]) -> str:
        key = m.group(1).lower()
        c = by[key]
        if key in seen:
            return str(c["name"])
        seen.add(key)
        return labels.get(key) or _described(c)

    out = pat.sub(sub, text) if pat else text
    return _LEFTOVER_AT.sub("", out)


def picture_prompt(text: str, cast: list[dict[str, Any]], style: str = "", first: int = 1) -> tuple[str, list[Path]]:
    """The Qwen Image prompt for a shot's starting picture, and the reference pictures it names as <image1>, ...
    (the named characters that have a picture). ``first`` numbers them from a later <imageK>, after other references
    the caller passes first."""
    named = mentioned(text, cast)
    refs = [(c, img) for c in named if (img := image_of(c)) is not None]
    if len(refs) + first - 1 > qwen.MAX_REFS:
        raise PodsmithError("VALIDATION_ERROR", f"A picture can use at most {qwen.MAX_REFS} reference pictures, "
                            "counting the characters it names that have a picture", 400)
    # The scene leads and the pictures are named only for how the characters look. Putting "X (description) looks
    # exactly as in <image1>" first made Qwen Image redraw the references side by side and ignore the scene (seen on
    # real Qwen Image 2.1 and NoctQ V4 with two characters, 2026-11-27); this wording gave one picture of the scene.
    labels = {c["name"].lower(): c["name"] for c, _ in refs}  # the picture shows the look: just the name
    parts = [expand(text.strip(), cast, labels)]
    if style.strip():
        parts.append(style.strip())
    if refs:
        who = [f"{c['name']} is the character in <image{k}>" for k, (c, _) in enumerate(refs, start=first)]
        listed = who[0] if len(who) == 1 else ", ".join(who[:-1]) + " and " + who[-1]
        one = len(refs) == 1
        parts.append(f"{listed}. Use {'their picture' if one else 'their pictures'} only for how they look (face, "
                     "hair and clothes), not for their pose or background: show them acting out this scene"
                     f"{'' if one else ' together'} in one new picture.")
    return "\n\n".join(parts), [img for _, img in refs]
