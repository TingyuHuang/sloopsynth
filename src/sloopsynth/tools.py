# SPDX-License-Identifier: GPL-3.0-only
"""Short jobs for an AI composing: hear a sound for a few seconds; fit a score to a video's length."""
from __future__ import annotations

import math
import re

from .chords import parse_chord, voice
from .engine import find_preset
from .notes import PADS, note_number
from .score import plan


def audition_score(sound: str, notes: str | None = None, params: dict | None = None, tempo: float = 100.0) -> dict:
    """a few seconds of one sound: a kit plays each drum, then a beat; a synth sound plays a phrase and a chord,
    or `notes`: notes in turn ("C4 E4 G4"), together ("[C4 E4 G4]"), or a chord name ("Am7")"""
    p = find_preset(sound)
    spec = {"sound": p.name, **(params or {})}
    if p.kind == "KIT":
        n = [[f"{i * 0.5}s", d.lower(), "0.25b"] for i, d in enumerate(PADS)]
        start = len(PADS) * 0.5 + 0.5
        beat = [[f"{start + i * 60 / tempo / 2:.4f}s", d] for i in range(16)
                for d in (["kick"] if i % 4 == 0 else []) + (["snare"] if i % 8 == 4 else []) + ["hat"]]
        spec["notes"] = n + [[t, d, "0.25b"] for t, d in beat]
        return {"tempo": tempo, "tracks": {"audition": spec}, "tail": 1.5}
    octave = 2 if p.kind == "BASS" else 4
    seq = []
    if notes:
        text = notes.strip()
        if re.fullmatch(r"\[.*\]", text):
            seq = [[f"1.1", text[1:-1].split(), "4b"]]
        else:
            toks = text.split()
            try:
                keys = [note_number(t) for t in toks]
                seq = [[f"{1 + i // 4}.{1 + i % 4}", k, "1b"] for i, k in enumerate(keys)]
            except ValueError:
                seq = []
                for i, t in enumerate(toks):          # chord names, a bar each
                    seq.append([f"{i + 1}.1", voice(parse_chord(t), 12 * (octave + 1) + 7), "3.5b"])
    else:
        c = 12 * (octave + 1)
        seq = [["1.1", c, "1b"], ["1.2", c + 4, "1b"], ["1.3", c + 7, "1b"], ["1.4", c + 12, "1b"],
               ["2.1", [c, c + 4, c + 7, c + 11] if p.kind != "BASS" else c, "3b"]]
    spec["notes"] = seq
    return {"tempo": tempo, "tracks": {"audition": spec}, "tail": 2.0}


def fit(score: dict, seconds: float) -> dict:
    """how to make `score` last `seconds`: the tempo that does it with the same bars, and how many bars it takes
    at the score's tempo"""
    s = dict(score)
    s.pop("length", None)
    p = plan(s)
    bpb = p.clock.beats_per_bar
    if p.bars:
        bars = p.bars
    else:
        last = max((n.at + n.length for n in p.notes), default=0.0)
        bars = max(1, math.ceil(last / p.clock.beat / bpb - 1e-6))
    music = bars * bpb * p.clock.beat
    exact = bars * bpb * 60.0 / seconds
    bar_s = bpb * p.clock.beat
    need = seconds / bar_s
    out = {"target_seconds": round(seconds, 3), "tempo": p.tempo, "bars": bars, "seconds_now": round(music, 3),
           "tempo_to_fit": round(exact, 2),
           "tempo_change_percent": round(100.0 * (exact / p.tempo - 1.0), 1),
           "bars_at_this_tempo": round(need, 2), "bar_seconds": round(bar_s, 3)}
    if abs(exact / p.tempo - 1.0) <= 0.08:
        out["advice"] = f"set \"tempo\": {round(exact, 2)}: the same bars then end at {seconds:.2f} s"
    else:
        out["advice"] = (f"{need:.1f} bars fit at {p.tempo:g} BPM ({bars} now): change the sections to about "
                         f"{round(need)} bars, then set \"tempo\" to {round(round(need) * bpb * 60.0 / seconds, 2)} "
                         f"to land exactly; or set \"length\" and let the end fade")
    return out

