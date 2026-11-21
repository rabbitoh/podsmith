"""Format presets for the AI script writer (MASTER_PROMPT §8.6)."""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "cohost": {
        "label": "Co-host chat",
        "speakers": 2,
        "structure": "Two hosts with distinct personalities talk through the topic like friends who know it well. "
        "Cold open hook, banter, then the substance, then a short wrap-up.",
        "backchannels": "frequent",
        "tags": "occasional",
    },
    "interview": {
        "label": "Interview",
        "speakers": 2,
        "structure": "A host interviews a guest expert. Host asks sharp, curious questions and follows up; the guest gives "
        "vivid, concrete answers with examples. Intro, 3-6 question arcs, closing question, thanks.",
        "backchannels": "moderate",
        "tags": "rare",
    },
    "debate": {
        "label": "Debate",
        "speakers": 3,
        "structure": "A moderator and two participants with opposing views. Opening statements, rebuttals, a clash on the "
        "strongest disagreement, closing statements. Keep it respectful but spirited.",
        "backchannels": "rare",
        "tags": "rare",
    },
    "news": {
        "label": "News roundup",
        "speakers": 2,
        "structure": "Two presenters run through the stories one by one: headline, what happened, why it matters, a quick "
        "reaction. Crisp transitions between stories. Use a chapter per story.",
        "backchannels": "rare",
        "tags": "none",
    },
    "explainer": {
        "label": "Explainer",
        "speakers": 2,
        "structure": "One expert explains, one curious host asks the questions the audience is thinking. Build from simple "
        "to nuanced, use analogies, recap at the end.",
        "backchannels": "moderate",
        "tags": "occasional",
    },
    "story": {
        "label": "Storytelling / audio drama",
        "speakers": 3,
        "structure": "A dramatised story with a narrator and characters. Scene-setting narration, dialogue with clear "
        "character voices, sound effect cues where they add atmosphere, a satisfying ending.",
        "backchannels": "rare",
        "tags": "occasional",
    },
    "comedy": {
        "label": "Comedy banter",
        "speakers": 2,
        "structure": "Two quick-witted hosts riff on the topic. Running jokes, callbacks, playful teasing, timing beats. "
        "Keep it good-natured.",
        "backchannels": "frequent",
        "tags": "frequent",
    },
    "narration": {
        "label": "Narration (single voice)",
        "speakers": 1,
        "structure": "A single narrator delivers a polished, well-paced piece: hook, body organised into clear sections, "
        "memorable close. No other speakers.",
        "backchannels": "none",
        "tags": "none",
    },
    "social": {
        "label": "Social short (30/60/90 s)",
        "speakers": 1,
        "structure": "A punchy short-form voiceover. The first sentence is a scroll-stopping hook. One idea, fast pace, "
        "strong final line or call to action. No chapters.",
        "backchannels": "none",
        "tags": "rare",
    },
}

WORDS_PER_MINUTE = 150

AU_RULES = (
    "Write in Australian English: Australian spelling (colour, organise, centre, program), metric units, day-month dates, "
    "and natural Australian idiom used sparingly and authentically (e.g. 'arvo', 'reckon', 'heaps', 'no worries') — never "
    "caricature or stack slang."
)
