# SPDX-License-Identifier: GPL-3.0-only
"""A score (a dict, usually from JSON) → stereo audio from the SLOOP 3 engine."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .engine import Engine
from .score import DEFAULT_TAIL, Plan, plan  # noqa: F401  (DEFAULT_TAIL: kept for callers)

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
    plan: Plan | None = None


def render(score, only: str | None = None) -> Result:
    """a score (dict) or a Plan → audio; only=<track name> plays that track alone (a stem: the shared
    reverb, delay and chorus carry only its sound)"""
    p = score if isinstance(score, Plan) else plan(score)
    eng = Engine(bpm=p.tempo)
    mix = {}
    for t in p.tracks.values():
        eng.sound(t.index, t.sound)
        mix[t.name] = {"level": t.level, "pan": t.pan, "reverb": t.reverb, "delay": t.delay, "chorus": t.chorus}

    def apply_mix(t):
        m = mix[t.name]
        eng.mix(t.index, level=m["level"] * (KIT_TRIM if t.drums else 1.0), pan=m["pan"], reverb=m["reverb"],
                delay=m["delay"], chorus=m["chorus"])

    for t in p.tracks.values():
        apply_mix(t)
    # (time, order, action): at one moment, changes first, then note offs, then note ons
    ev = []
    for c in p.changes:
        ev.append((c.at, 0, c))
    for n in p.notes:
        if only is not None and n.track != only:
            continue
        ev.append((n.at, 2, n))
        ev.append((n.at + n.length, 1, n))
    ev.sort(key=lambda e: (e[0], e[1]))

    active = {}

    def do(e):
        at, kind, x = e
        if kind == 0:
            t = p.tracks[x.track]
            if x.what == "param":
                eng.set_raw(t.index, x.k, x.value)
            else:
                mix[t.name][x.k] = x.value
                apply_mix(t)
        else:
            # one key held twice on a track (overlapping notes): the second restarts it, and it ends with the last
            k = (x.track, x.key)
            held = active.get(k, 0)
            if kind == 1:
                active[k] = held - 1
                if held == 1:
                    eng.note_off(p.tracks[x.track].index, x.key)
            else:
                if held:
                    eng.note_off(p.tracks[x.track].index, x.key)
                active[k] = held + 1
                eng.note_on(p.tracks[x.track].index, x.key, x.vel)

    total = p.length
    nblocks = int(np.ceil(total * eng.rate / eng.block))
    chunks, b, i = [], 0, 0
    while b < nblocks:
        # every event whose time falls in this block starts at the block's start (a block = 1.45 ms)
        while i < len(ev) and ev[i][0] * eng.rate < (b + 1) * eng.block - eng.block / 2:
            do(ev[i])
            i += 1
        nxt = nblocks if i >= len(ev) else min(nblocks, max(b + 1, int(ev[i][0] * eng.rate / eng.block + 0.5)))
        chunks.append(eng.render_blocks(nxt - b))
        b = nxt
    audio = np.concatenate(chunks) if chunks else np.zeros((0, 2), np.float32)
    return Result(audio[: int(round(total * eng.rate))], eng.rate, {n: t.index for n, t in p.tracks.items()},
                  {n: t.sound for n, t in p.tracks.items()},
                  sum(1 for n in p.notes if only is None or n.track == only), p)
