"""Per-voice effects for character voices (giants, goblins, spirits, constructs…), built from FFmpeg filters.

Speech engines design and clone realistic human voices; effects push them past human range. A voice's effects are
applied to derived copies of its takes (the dry take is kept), so changing an effect never re-renders speech.
Every chain keeps the take's length (pitch shifts use rubberband at tempo 1; reverb tails are trimmed) so timeline
timings and word captions stay valid.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..util.hashing import sha256_obj


@dataclass
class Effects:
    preset: str = "none"
    pitch: float = 0.0  # semitones, -12..+12
    formant: str = "auto"  # "shifted" (size changes with pitch), "preserved" (natural), "auto" (preset decides)
    reverb: float = 0.0  # 0..1 (room size and level)
    extra: list[str] = field(default_factory=list)  # preset-only filters (never from user input)

    def is_active(self) -> bool:
        return self.preset != "none" or abs(self.pitch) > 0.01 or self.reverb > 0.01


# preset -> (pitch semitones, formant mode, reverb, extra filters)
PRESETS: dict[str, dict[str, Any]] = {
    "none": {"label": "None", "pitch": 0.0, "formant": "preserved", "reverb": 0.0, "extra": []},
    "giant": {"label": "Giant", "pitch": -4.0, "formant": "shifted", "reverb": 0.25,
              "extra": ["lowshelf=g=4:f=180"]},
    "goblin": {"label": "Goblin / imp", "pitch": 4.0, "formant": "shifted", "reverb": 0.0,
               "extra": ["equalizer=f=2500:t=q:w=1.2:g=3"]},
    "fairy": {"label": "Fairy / sprite", "pitch": 6.0, "formant": "shifted", "reverb": 0.35,
              "extra": ["chorus=0.6:0.9:40|60:0.4|0.3:0.25|0.4:2|2.3"]},
    "ethereal": {"label": "Ethereal spirit", "pitch": 1.0, "formant": "preserved", "reverb": 0.7,
                 "extra": ["chorus=0.5:0.9:50|70:0.4|0.32:0.25|0.4:2|1.3", "highpass=f=140"]},
    "demon": {"label": "Demon", "pitch": -6.0, "formant": "shifted", "reverb": 0.4,
              "extra": ["acrusher=bits=10:mix=0.25:mode=log", "lowshelf=g=5:f=150"]},
    "ghost": {"label": "Ghost / wraith", "pitch": -1.0, "formant": "preserved", "reverb": 0.8,
              "extra": ["highpass=f=300", "flanger=delay=4:depth=3:speed=0.3"]},
    "construct": {"label": "Construct / robot", "pitch": -2.0, "formant": "preserved", "reverb": 0.1,
                  "extra": ["afftfilt=real='hypot(re,im)':imag='0':win_size=512:overlap=0.75",
                            "flanger=delay=2:depth=1:speed=0.5"]},
    "deep": {"label": "Deeper (natural)", "pitch": -3.0, "formant": "preserved", "reverb": 0.0, "extra": []},
    "higher": {"label": "Higher (natural)", "pitch": 3.0, "formant": "preserved", "reverb": 0.0, "extra": []},
    "radio": {"label": "Old radio", "pitch": 0.0, "formant": "preserved", "reverb": 0.0,
              "extra": ["highpass=f=400", "lowpass=f=3200", "acrusher=bits=12:mix=0.15:mode=log"]},
}
PITCH_RANGE = 12.0


def from_dict(raw: dict[str, Any] | None) -> Effects:
    """User settings -> Effects, clamped. Only presets contribute raw filter strings."""
    raw = raw or {}
    preset = str(raw.get("preset") or "none")
    if preset not in PRESETS:
        preset = "none"
    p = PRESETS[preset]
    pitch = float(raw["pitch"]) if raw.get("pitch") is not None else float(p["pitch"])
    reverb = float(raw["reverb"]) if raw.get("reverb") is not None else float(p["reverb"])
    formant = str(raw.get("formant") or "auto")
    if formant not in ("auto", "shifted", "preserved"):
        formant = "auto"
    return Effects(preset=preset, pitch=max(-PITCH_RANGE, min(PITCH_RANGE, pitch)), formant=formant,
                   reverb=max(0.0, min(1.0, reverb)), extra=list(p["extra"]))


def to_dict(fx: Effects) -> dict[str, Any]:
    d = asdict(fx)
    d.pop("extra")
    return d


def effect_hash(fx: Effects) -> str:
    return sha256_obj({**asdict(fx), "v": 1})[:12]


def _reverb(amount: float) -> str:
    """A small multi-tap echo: amount scales the delays (room size) and the decays (level)."""
    delays = [round(d * (0.6 + amount)) for d in (37, 61, 89, 127)]
    decays = [round(g * amount, 3) for g in (0.55, 0.42, 0.32, 0.24)]
    return f"aecho=0.85:0.9:{'|'.join(map(str, delays))}:{'|'.join(map(str, decays))}"


def build_filter(fx: Effects, duration_s: float | None = None) -> str | None:
    """FFmpeg -af chain for these effects (None when inactive). Length is kept to `duration_s` when given."""
    if not fx.is_active():
        return None
    chain: list[str] = []
    if abs(fx.pitch) > 0.01:
        mode = fx.formant if fx.formant != "auto" else PRESETS[fx.preset]["formant"]
        chain.append(f"rubberband=pitch={2 ** (fx.pitch / 12):.5f}:formant={mode}:transients=smooth")
    chain += fx.extra
    if fx.reverb > 0.01:
        chain.append(_reverb(fx.reverb))
    chain.append("alimiter=limit=0.95:level=disabled")  # effects can add level; never clip
    if duration_s is not None:
        chain.append(f"atrim=duration={duration_s:.3f}")
    return ",".join(chain)


def preset_list() -> list[dict[str, Any]]:
    return [{"id": k, "label": v["label"], "pitch": v["pitch"], "formant": v["formant"], "reverb": v["reverb"]}
            for k, v in PRESETS.items()]


# ---- derived (effected) take files ----------------------------------------------------------------


def fx_file(take_path: Path, fx: Effects) -> Path:
    """Where the effected copy of a take lives (beside the take, keyed by the effect settings)."""
    return take_path.parent / "fx" / f"{take_path.stem}.{effect_hash(fx)}.wav"


def ensure_fx(take_path: Path, fx: Effects) -> Path:
    """The take with effects applied (rendered once, then reused); the dry take itself when inactive."""
    if not fx.is_active() or not take_path.exists():
        return take_path
    out = fx_file(take_path, fx)
    if out.exists():
        return out
    from . import ffmpeg
    from . import io as aio

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".tmp-{out.name}")
    chain = build_filter(fx, aio.duration_ms(take_path) / 1000)
    ffmpeg.run(["-i", str(take_path), "-af", str(chain), "-ac", "1", "-c:a", "pcm_f32le", "-ar", str(aio.SR), str(tmp)])
    tmp.replace(out)
    return out


def playback_path(take_path: Path, fx: Effects) -> Path:
    """For listing/playback: the effected copy if it is ready, otherwise the dry take (never blocks)."""
    if fx.is_active():
        out = fx_file(take_path, fx)
        if out.exists():
            return out
    return take_path
