# SPDX-License-Identifier: GPL-3.0-only
"""A score (a dict, usually from JSON) → stereo audio from the SLOOP 3 engine."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .engine import Engine, find_preset
from .notes import Clock, drum_pad, note_number

DEFAULT_TAIL = 2.0      # seconds after the last note, for releases and echoes
# the kits peak about 10 dB over the synth sounds at the same level (measured, examples/hello.json): trimmed so that
# level 0.7 on a kit sits with level 0.7 on a synth
KIT_TRIM = 0.3


@dataclass
class Result:
    audio: np.ndarray                   # float32 (frames, 2) at `rate`
    rate: float
    tracks: dict[str, int] = field(default_factory=dict)       # name → engine track
    sounds: dict[str, str] = field(default_factory=dict)       # name → sound
    notes: int = 0


def _events(score: dict, eng: Engine):
    clock = Clock(score.get("tempo", 120), score.get("meter", "4/4"))
    tracks = score.get("tracks") or {}
    if not tracks:
        raise ValueError("the score has no tracks")
    if len(tracks) > eng.tracks:
        raise ValueError(f"at most {eng.tracks} tracks; the score has {len(tracks)}")
    ev, idx, sounds, last, count = [], {}, {}, 0.0, 0
    for t, (name, spec) in enumerate(tracks.items()):
        spec = spec or {}
        sound = spec.get("sound") or spec.get("kit")
        if not sound:
            raise ValueError(f"track {name!r} has no sound")
        p = eng.sound(t, sound)
        drum = p.kind == "KIT"
        eng.mix(t, level=float(spec.get("level", 0.7)) * (KIT_TRIM if drum else 1.0), pan=float(spec.get("pan", 0.0)),
                reverb=float(spec.get("reverb", 0.0)), delay=float(spec.get("delay", 0.0)),
                chorus=float(spec.get("chorus", 0.0)))
        idx[name], sounds[name] = t, p.name
        for k, n in enumerate(spec.get("notes") or []):
            try:
                at, what, dur = n[0], n[1], n[2] if len(n) > 2 else "0.25b"
                vel = float(n[3]) if len(n) > 3 else 0.8
                vel = vel / 127.0 if vel > 1.0 else vel
                start, length = clock.at(at), clock.length(dur)
                key = drum_pad(what) if drum else note_number(what)
            except (ValueError, IndexError, TypeError) as e:
                raise ValueError(f"track {name!r}, note {k + 1} {n!r}: {e}") from None
            ev.append((start, 1, t, key, vel))
            ev.append((start + max(length, 0.005), 0, t, key, 0.0))
            last = max(last, start + length)
            count += 1
    ev.sort(key=lambda e: (e[0], e[1]))     # at one moment: offs first
    return ev, idx, sounds, last, count, clock


def render(score: dict) -> Result:
    eng = Engine(bpm=float(score.get("tempo", 120)))
    ev, idx, sounds, last, count, clock = _events(score, eng)
    if "length" in score:
        L = score["length"]
        total = clock.length(L) if isinstance(L, str) and not L.endswith("s") else clock.at(L)
    else:
        total = last + DEFAULT_TAIL
    nblocks = int(np.ceil(total * eng.rate / eng.block))
    chunks, b, i = [], 0, 0
    while b < nblocks:
        # every event whose time falls in this block starts at the block's start (a block = 1.45 ms)
        while i < len(ev) and ev[i][0] * eng.rate < (b + 1) * eng.block - eng.block / 2:
            at, on, t, key, vel = ev[i]
            (eng.note_on(t, key, vel) if on else eng.note_off(t, key))
            i += 1
        nxt = nblocks if i >= len(ev) else min(nblocks, max(b + 1, int(ev[i][0] * eng.rate / eng.block + 0.5)))
        chunks.append(eng.render_blocks(nxt - b))
        b = nxt
    audio = np.concatenate(chunks) if chunks else np.zeros((0, 2), np.float32)
    return Result(audio[: int(round(total * eng.rate))], eng.rate, idx, sounds, count)
