"""AI writer: ingestion, outline -> segments insertion, segment regeneration (fake provider, no network)."""

from __future__ import annotations

import io
import os

import pytest
from conftest import Api

from podsmith.ai import ingest, writer
from podsmith.ai.providers.base import Usage
from podsmith.ai.schemas import Outline, OutlineSegment, ScriptLine, ScriptSegment


class FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate(self, prompt, schema, max_tokens, progress, usage: Usage):  # noqa: ANN001, ANN201
        self.calls.append(prompt.task)
        usage.add(input_tokens=100, output_tokens=50, cache_read_input_tokens=80 if len(self.calls) > 1 else 0)
        assert "Cast (use these exact keys)" in prompt.prefix
        if schema is Outline:
            return Outline(title="Flat whites", summary="Coffee chat", segments=[
                OutlineSegment(id="seg1", title="Origins", goal="history", key_points=["Melbourne vs Sydney"],
                               target_minutes=0.2, speakers=["MIA", "JACK"]),
                OutlineSegment(id="seg2", title="Hot takes", goal="opinions", key_points=["oat milk"],
                               target_minutes=0.2, speakers=["MIA", "JACK"]),
            ])
        seg_id = "seg2" if "Hot takes" in prompt.task.split("Write the script for")[1] else "seg1"
        extra = " punchier" if "punchier" in prompt.prefix else ""
        return ScriptSegment(segment_id=seg_id, summary_for_next="they discussed coffee", lines=[
            ScriptLine(kind="chapter", text="Origins" if seg_id == "seg1" else "Hot takes"),
            ScriptLine(kind="speech", speaker="MIA", text=f"So who invented the flat white{extra}?", emotion="playful", intensity=0.7),
            ScriptLine(kind="backchannel", speaker="jack", text="mm-hm"),
            ScriptLine(kind="speech", speaker="JACK", text="Honestly mate, that's a fight for the ages [laugh]", overlap_ms=-250),
            ScriptLine(kind="pause", text="1.5s"),
            ScriptLine(kind="speech", speaker="UNKNOWN", text="And that's the segment."),
        ])


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    p = FakeProvider()
    monkeypatch.setattr(writer, "make_provider", lambda *a, **k: p)
    return p


def _project(api: Api) -> str:
    p = api.post("/projects", {"name": "AI ep", "type": "podcast", "speakers": [{"name": "MIA"}, {"name": "JACK"}]})
    return p["id"]


def test_ingest_text_and_docx() -> None:
    import docx

    d = docx.Document()
    d.add_paragraph("Hello from a document.")
    buf = io.BytesIO()
    d.save(buf)
    assert "Hello from a document." in ingest.file_text("a.docx", buf.getvalue())
    assert ingest.file_text("a.md", b"# Title\nBody") == "# Title\nBody"
    from podsmith.errors import PodsmithError

    with pytest.raises(PodsmithError):
        ingest.file_text("a.xyz", b"x")


def test_outline_and_script_insertion(api: Api, fake: FakeProvider) -> None:
    pid = _project(api)
    r = api.raw("POST", f"/projects/{pid}/ai/sources", data={"kind": "topic", "text": "Flat whites in Australia"})
    assert r.status_code == 200, r.text
    out = api.post(f"/projects/{pid}/ai/outline", {"provider": "ollama", "model": "x", "preset": "cohost", "minutes": 0.4})
    job = api.wait_job(out["job_id"])
    assert job["status"] == "done", job
    run = api.get(f"/projects/{pid}/ai/run")
    assert [s["id"] for s in run["outline"]["segments"]] == ["seg1", "seg2"]

    sj = api.post(f"/projects/{pid}/ai/script", {"run_id": out["run_id"]})
    done = api.wait_job(sj["job_id"])
    assert done["status"] == "done", done
    lines = api.get(f"/projects/{pid}/lines")
    assert len(lines) == 12
    speakers = {s["name"]: s["id"] for s in api.get(f"/projects/{pid}/speakers")}
    first_speech = next(ln for ln in lines if ln["kind"] == "speech")
    assert first_speech["speaker_id"] == speakers["MIA"] and first_speech["delivery"]["emotion"] == "playful"
    bc = next(ln for ln in lines if ln["kind"] == "backchannel")
    assert bc["speaker_id"] == speakers["JACK"] and bc["parent_line_id"] == first_speech["id"]
    over = next(ln for ln in lines if "fight for the ages" in ln["text"])
    assert over["gap_ms"] == -250
    pause = next(ln for ln in lines if ln["kind"] == "pause")
    assert pause["cue"] == {"ms": 1500}
    unknown = next(ln for ln in lines if ln["text"] == "And that's the segment.")
    assert unknown["speaker_id"] == speakers["MIA"]  # unknown cast key falls back to the first speaker
    assert [ln["text"] for ln in lines if ln["kind"] == "chapter"] == ["Origins", "Hot takes"]
    # the prefix is reused between calls (prompt caching relies on it)
    run = api.get(f"/projects/{pid}/ai/run")
    assert run["usage"]["cache_read_input_tokens"] > 0

    # regenerate only segment 1 with an instruction: its lines are replaced in place
    rj = api.post(f"/projects/{pid}/ai/script", {"run_id": out["run_id"], "segment_ids": ["seg1"], "instruction": "make it punchier"})
    api.wait_job(rj["job_id"])
    lines2 = api.get(f"/projects/{pid}/lines")
    assert len(lines2) == 12
    assert lines2[1]["text"].endswith("punchier?")
    assert lines2[6]["text"] == "Hot takes"


def test_outline_requires_key_for_claude(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pid = _project(api)
    r = api.raw("POST", f"/projects/{pid}/ai/outline", json={"provider": "claude", "preset": "cohost", "minutes": 5})
    assert r.status_code == 400 and r.json()["error"]["code"] == "NO_API_KEY"


@pytest.mark.live
@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="no ANTHROPIC_API_KEY")
def test_claude_live_outline() -> None:
    from podsmith.ai.prompts import SYSTEM
    from podsmith.ai.providers.base import Prompt
    from podsmith.ai.providers.claude import ClaudeProvider

    p = ClaudeProvider(os.environ["ANTHROPIC_API_KEY"], "claude-haiku-5-5", "low")
    usage = Usage()
    o = p.generate(Prompt(SYSTEM, "Cast (use these exact keys):\n- MIA: host\n- JACK: guest\nNo source documents.",
                          "Create an outline with 2 segments totalling 2 minutes about flat whites."), Outline, 4000, None, usage)
    assert len(o.segments) >= 1 and usage.output_tokens > 0


def test_script_lines_accept_local_model_near_misses() -> None:
    """LM Studio answered intensity 2 on every line, which failed the whole segment and cost a slow retry."""
    from podsmith.ai.schemas import ScriptLine

    assert ScriptLine.model_validate({"kind": "speech", "text": "Hi", "intensity": 2}).intensity == 0.2
    assert ScriptLine.model_validate({"kind": "speech", "text": "Hi", "intensity": 75}).intensity == 0.75
    assert ScriptLine.model_validate({"kind": "speech", "text": "Hi", "intensity": -1}).intensity == 0.0
    assert ScriptLine.model_validate({"kind": "speech", "text": "Hi", "intensity": None}).intensity == 0.5
    line = ScriptLine.model_validate({"kind": "speech", "text": "Hi", "emotion": "Excitedly"})
    assert line.emotion == "excited"
    line = ScriptLine.model_validate({"kind": "speech", "text": "Hi", "emotion": "curious", "direction": "leaning in"})
    assert line.emotion == "neutral" and line.direction == "leaning in, curious"
