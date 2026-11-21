"""Take quality checks (MASTER_PROMPT §8.5 C). Pure functions over audio + transcript."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from .io import clipping_ratio, longest_internal_silence_ms

TAG_RE = re.compile(r"\[[^\[\]]*\]")  # non-verbal tags and delivery cues alike are not spoken

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_to_words(n: int) -> str:
    if n < 0:
        return "minus " + number_to_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        rest = n % 100
        return _ONES[n // 100] + " hundred" + ("" if rest == 0 else " and " + number_to_words(rest))
    for div, name in ((1_000_000_000, "billion"), (1_000_000, "million"), (1000, "thousand")):
        if n >= div:
            rest = n % div
            return number_to_words(n // div) + f" {name}" + ("" if rest == 0 else (" and " if rest < 100 else " ") + number_to_words(rest))
    return str(n)


def spoken_text(text: str) -> str:
    """Strip non-verbal tags and delivery cues so QA compares only words meant to be spoken."""
    return " ".join(TAG_RE.sub(" ", text).split())


def normalize_words(text: str) -> list[str]:
    t = spoken_text(text).lower()
    t = t.replace("’", "'").replace("‘", "'").replace("—", " ").replace("–", " ").replace("-", " ")
    t = re.sub(r"(\d+)%", r"\1 percent", t)
    t = re.sub(r"\$(\d+)", r"\1 dollars", t)
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = re.sub(r"\b(\d+)\b", lambda m: number_to_words(int(m.group(1))) if len(m.group(1)) < 10 else m.group(1), t)
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    words = [w.strip("'") for w in t.split()]
    return [w for w in words if w]


def wer(reference: str, hypothesis: str) -> float:
    ref = normalize_words(reference)
    hyp = normalize_words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1] / len(ref)


@dataclass
class QaThresholds:
    wer_max: float = 0.20
    cps_min: float = 6.0
    cps_max: float = 25.0
    silence_max_ms: int = 2000
    duration_ratio_min: float = 0.4
    duration_ratio_max: float = 2.5
    clipping_max: float = 0.001
    min_words_for_wer: int = 4

    @classmethod
    def from_settings(cls, s: dict[str, Any]) -> QaThresholds:
        keys = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in s.items() if k in keys})


@dataclass
class QaReport:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    wer: float | None = None
    cps: float | None = None
    clipping: float = 0.0
    silence_ms: int = 0
    duration_ratio: float | None = None
    transcript: str | None = None
    skipped: list[str] = field(default_factory=list)

    def score(self) -> tuple[int, float]:
        """Lower is better: (failed checks, wer)."""
        return (len(self.reasons), self.wer if self.wer is not None else 0.0)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate(text: str, audio: np.ndarray, sr: int, transcript: str | None, speed: float = 1.0,
             th: QaThresholds | None = None) -> QaReport:
    th = th or QaThresholds()
    spoken = spoken_text(text)
    duration_s = len(audio) / sr if sr else 0.0
    reasons: list[str] = []
    skipped: list[str] = []
    rep = QaReport(passed=True)

    chars = len(re.sub(r"\s+", "", spoken))
    if duration_s > 0 and chars >= 8:
        rep.cps = round(chars / duration_s / max(0.5, speed), 2)
        if rep.cps < th.cps_min:
            reasons.append(f"too slow / rambling ({rep.cps} chars/s)")
        elif rep.cps > th.cps_max:
            reasons.append(f"too fast / truncated ({rep.cps} chars/s)")
        expected = chars / 15.0 / max(0.5, speed)
        rep.duration_ratio = round(duration_s / expected, 2) if expected > 0 else None
        if rep.duration_ratio is not None and not (th.duration_ratio_min <= rep.duration_ratio <= th.duration_ratio_max):
            reasons.append(f"unexpected duration (×{rep.duration_ratio} of estimate)")
    rep.clipping = round(clipping_ratio(audio), 5)
    if rep.clipping > th.clipping_max:
        reasons.append(f"clipping ({rep.clipping * 100:.2f}% of samples)")
    rep.silence_ms = longest_internal_silence_ms(audio, sr)
    if rep.silence_ms > th.silence_max_ms:
        reasons.append(f"long internal silence ({rep.silence_ms} ms)")

    if transcript is None:
        skipped.append("wer")
    else:
        rep.transcript = transcript
        if len(normalize_words(spoken)) >= th.min_words_for_wer:
            rep.wer = round(wer(spoken, transcript), 3)
            if rep.wer > th.wer_max:
                reasons.append(f"words don't match script (WER {rep.wer * 100:.0f}%)")
        else:
            skipped.append("wer (line too short)")
    rep.reasons = reasons
    rep.skipped = skipped
    rep.passed = not reasons
    return rep
