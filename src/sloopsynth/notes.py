# SPDX-License-Identifier: GPL-3.0-only
"""Note names, drum names, and the score's time words ("3.2" = bar 3 beat 2, "1.5b", "2bar", "0.25s")."""
from __future__ import annotations

import re

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NOTE = re.compile(r"^([A-Ga-g])([#b♯♭]*)(-?\d+)$")

# the drum track's 16 sounds (SLOOP 3 fw/main.c PAD) and the General MIDI notes that reach them (app/midi.c GM_IN)
PADS = ["KICK", "KICK2", "SNARE", "CLAP", "HAT", "OPEN", "PEDAL", "RIM",
        "SNR2", "TOM-L", "TOM-H", "CRASH", "RIDE", "SHAKE", "CONGA", "BELL"]
_GM_IN = [1, 0, 7, 2, 3, 8, 9, 4, 9, 6, 9, 5, 10, 10, 11, 10,
          12, 11, 12, 13, 11, 15, 11, -1, 12, 14, 14, 14, 14, 14, 14, 14,
          15, 15, 13, 13, -1, -1, -1, -1, 7, 7, 7, -1, -1, 15, 15, 13]   # notes 35 .. 82
DRUM_ALIASES = {"KICK": 0, "BD": 0, "BASS DRUM": 0, "KICK2": 1, "SNARE": 2, "SD": 2, "CLAP": 3, "HAT": 4, "HH": 4,
                "CLOSED HAT": 4, "CH": 4, "OPEN": 5, "OPEN HAT": 5, "OH": 5, "PEDAL": 6, "PEDAL HAT": 6, "RIM": 7,
                "SIDESTICK": 7, "SNR2": 8, "SNARE2": 8, "TOM-L": 9, "TOM LOW": 9, "LOW TOM": 9, "TOM-H": 10,
                "TOM HIGH": 10, "HIGH TOM": 10, "TOM": 10, "CRASH": 11, "RIDE": 12, "SHAKE": 13, "SHAKER": 13,
                "CONGA": 14, "BELL": 15, "COWBELL": 15}


def note_number(x) -> int:
    """'C4' = 60 (middle C), 'F#2', 'Bb3', or a MIDI number."""
    if isinstance(x, (int, float)):
        n = int(x)
    else:
        s = str(x).strip()
        if s.lstrip("-").isdigit():
            n = int(s)
        else:
            m = _NOTE.match(s)
            if not m:
                raise ValueError(f"not a note: {x!r} (use names like C4, F#2, Bb3, or MIDI numbers; C4 = 60)")
            n = _PC[m.group(1).upper()] + 12 * (int(m.group(3)) + 1)
            for a in m.group(2):
                n += 1 if a in "#♯" else -1
    if not 0 <= n <= 127:
        raise ValueError(f"note {x!r} is outside MIDI 0..127")
    return n


def drum_pad(x) -> int:
    """A drum sound: its name (kick, snare, hat, open, crash, ...), or a General MIDI drum note (36 = kick)."""
    if isinstance(x, str) and not x.strip().isdigit():
        k = x.strip().upper()
        if k in DRUM_ALIASES:
            return DRUM_ALIASES[k]
        raise ValueError(f"unknown drum {x!r}; use one of: {', '.join(p.lower() for p in PADS)}")
    n = int(x)
    if 35 <= n <= 82 and _GM_IN[n - 35] >= 0:
        return _GM_IN[n - 35]
    raise ValueError(f"General MIDI drum note {n} has no sound on the drum track")


class Clock:
    """Turns the score's time words into seconds. Constant tempo and meter (tempo changes come later)."""

    def __init__(self, tempo: float = 120.0, meter: str = "4/4"):
        num, den = (int(v) for v in str(meter).split("/"))
        self.tempo, self.beats_per_bar = float(tempo), num * 4.0 / den
        self.beat = 60.0 / self.tempo

    def at(self, x) -> float:
        """A moment: 'bar.beat' ('1.1' is the start, '3.2.5' = bar 3 beat 2.5), '12.4s', or seconds as a number."""
        if isinstance(x, (int, float)):
            return float(x)
        s = str(x).strip()
        if s.endswith("s") and not s.endswith("bars"):
            return float(s[:-1])
        parts = s.split(".")
        if len(parts) == 1:
            bar, beat = int(parts[0]), 1.0
        elif len(parts) == 2:
            bar, beat = int(parts[0]), float(parts[1])
        elif len(parts) == 3:
            bar, beat = int(parts[0]), float(parts[1] + "." + parts[2])
        else:
            raise ValueError(f"not a time: {x!r} (use 'bar.beat' like '3.2', or seconds like '12.4s')")
        if bar < 1 or beat < 1:
            raise ValueError(f"bars and beats count from 1: {x!r}")
        return ((bar - 1) * self.beats_per_bar + (beat - 1)) * self.beat

    def length(self, x) -> float:
        """A duration: '1.5b' beats, '2bar' bars, '0.3s' seconds; a bare number = beats."""
        if isinstance(x, (int, float)):
            return float(x) * self.beat
        s = str(x).strip().lower()
        for suf, mul in (("bars", self.beats_per_bar * self.beat), ("bar", self.beats_per_bar * self.beat),
                         ("b", self.beat), ("ms", 0.001), ("s", 1.0)):
            if s.endswith(suf):
                return float(s[: -len(suf)]) * mul
        return float(s) * self.beat
