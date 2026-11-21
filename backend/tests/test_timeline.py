from __future__ import annotations

from podsmith.audio.timeline import (
    AFTER_CHAPTER_MS,
    MIN_OVERLAP_OFFSET_MS,
    LayoutParams,
    LineIn,
    compute,
    jitter_ms,
)

NOJIT = LayoutParams(jitter=False)


def L(id: str, spk: str | None = "a", text: str = "Hello there.", dur: int | None = 1000, **kw) -> LineIn:  # noqa: A002
    return LineIn(id=id, kind=kw.pop("kind", "speech"), speaker_id=spk, text=text, duration_ms=dur, **kw)


def test_basic_gaps() -> None:
    lay = compute([L("1", "a"), L("2", "a"), L("3", "b"), L("4", "a", text="Really?"), L("5", "b")], NOJIT)
    starts = [c.start_ms for c in lay.clips]
    assert starts[0] == 0
    assert starts[1] == 1000 + 120  # same speaker
    assert starts[2] == starts[1] + 1000 + 280  # speaker change
    assert starts[4] == starts[3] + 1000 + 200  # after question
    assert lay.duration_ms == lay.clips[-1].end_ms


def test_pace_scales_auto_gaps() -> None:
    lay = compute([L("1", "a"), L("2", "b")], LayoutParams(pace=2.0, jitter=False))
    assert lay.clips[1].start_ms == 1000 + 560


def test_explicit_gap_and_overlap_clamp() -> None:
    lay = compute([L("1", "a"), L("2", "b", gap_ms=-300), L("3", "a", gap_ms=-5000)], NOJIT)
    assert lay.clips[1].start_ms == 700 and lay.clips[1].overlap
    # line 3 cannot start before line 2 start + MIN_OVERLAP_OFFSET
    assert lay.clips[2].start_ms == lay.clips[1].start_ms + MIN_OVERLAP_OFFSET_MS


def test_short_interjection_does_not_pull_cursor_back() -> None:
    lay = compute([L("1", "a", dur=3000), L("2", "b", dur=400, gap_ms=-2000), L("3", "a")], NOJIT)
    # line 3 follows the end of line 1 (the later end), not line 2
    assert lay.clips[2].start_ms >= 3000


def test_backchannel_anchors_to_parent() -> None:
    lay = compute([L("1", "a", dur=2000), L("bc", "b", dur=300, kind="backchannel", anchor_ratio=0.5), L("2", "a")], NOJIT)
    bc = lay.clips[1]
    assert bc.start_ms == 1000 and bc.gain_db < 0
    assert lay.clips[2].start_ms == 2000 + 120  # main cursor unaffected


def test_chapters_cues_pauses() -> None:
    lines = [
        LineIn(id="c1", kind="chapter", text="Intro"),
        LineIn(id="m1", kind="music_cue", cue={"asset": "theme"}),
        L("1", "a"),
        LineIn(id="p", kind="pause", cue={"ms": 1500}),
        L("2", "b"),
        LineIn(id="c2", kind="chapter", text="Part two"),
        L("3", "a"),
    ]
    lay = compute(lines, NOJIT)
    assert lay.chapters[0].start_ms == 0
    assert lay.cues[0].start_ms == 0
    one, two, three = lay.clips
    assert two.start_ms == one.end_ms + 280 + 1500
    assert lay.chapters[1].start_ms == two.end_ms + AFTER_CHAPTER_MS
    assert three.start_ms == two.end_ms + AFTER_CHAPTER_MS


def test_pinned_start_and_estimates() -> None:
    lay = compute([L("1", "a"), L("2", "b", pinned_start_ms=5000), L("3", "a", dur=None, text="Twelve chars")], NOJIT)
    assert lay.clips[1].start_ms == 5000
    assert lay.clips[2].estimated and lay.clips[2].start_ms == 6000 + 280


def test_jitter_is_deterministic_and_bounded() -> None:
    assert jitter_ms("abc") == jitter_ms("abc")
    assert all(-70 <= jitter_ms(str(i)) <= 70 for i in range(500))
    lay1 = compute([L("x", "a"), L("y", "b")])
    lay2 = compute([L("x", "a"), L("y", "b")])
    assert lay1.clips[1].start_ms == lay2.clips[1].start_ms


def test_no_same_track_overlap_without_explicit_overlap() -> None:
    lines = [L(str(i), "a" if i % 3 else "b", dur=800 + (i * 37) % 500) for i in range(60)]
    lay = compute(lines, LayoutParams())
    by_spk: dict[str, list] = {}
    for c in lay.clips:
        by_spk.setdefault(c.speaker_id, []).append(c)
    for clips in by_spk.values():
        for a, b in zip(clips, clips[1:], strict=False):
            assert b.start_ms >= a.end_ms
