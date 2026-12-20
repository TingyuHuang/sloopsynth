# SPDX-License-Identifier: GPL-3.0-only
"""Chord names (C, G7, Am, F/A, Bbmaj7) and scale degrees in a key (1 5 6m 4, b7, 57 = the 5 chord with a 7th)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_MAJOR = [0, 2, 4, 5, 7, 9, 11]
_MINOR = [0, 2, 3, 5, 7, 8, 10]

QUALITIES = {
    "": (0, 4, 7), "maj": (0, 4, 7), "M": (0, 4, 7),
    "m": (0, 3, 7), "min": (0, 3, 7), "-": (0, 3, 7),
    "5": (0, 7),
    "7": (0, 4, 7, 10), "dom7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11), "M7": (0, 4, 7, 11), "Δ": (0, 4, 7, 11), "Δ7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10), "min7": (0, 3, 7, 10), "-7": (0, 3, 7, 10),
    "mmaj7": (0, 3, 7, 11), "m(maj7)": (0, 3, 7, 11), "mM7": (0, 3, 7, 11),
    "dim": (0, 3, 6), "°": (0, 3, 6), "o": (0, 3, 6),
    "dim7": (0, 3, 6, 9), "°7": (0, 3, 6, 9), "o7": (0, 3, 6, 9),
    "m7b5": (0, 3, 6, 10), "ø": (0, 3, 6, 10), "ø7": (0, 3, 6, 10),
    "aug": (0, 4, 8), "+": (0, 4, 8), "aug7": (0, 4, 8, 10), "+7": (0, 4, 8, 10), "7#5": (0, 4, 8, 10),
    "sus2": (0, 2, 7), "sus4": (0, 5, 7), "sus": (0, 5, 7), "7sus4": (0, 5, 7, 10), "7sus": (0, 5, 7, 10),
    "6": (0, 4, 7, 9), "m6": (0, 3, 7, 9), "69": (0, 4, 7, 9, 14),
    "add9": (0, 4, 7, 14), "add2": (0, 2, 4, 7), "madd9": (0, 3, 7, 14),
    "9": (0, 4, 7, 10, 14), "maj9": (0, 4, 7, 11, 14), "m9": (0, 3, 7, 10, 14),
    "7b9": (0, 4, 7, 10, 13), "7#9": (0, 4, 7, 10, 15),
    "11": (0, 4, 7, 10, 14, 17), "m11": (0, 3, 7, 10, 14, 17), "13": (0, 4, 7, 10, 14, 21),
}
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹♯♭", "0123456789#b")
_NAME = re.compile(r"^([A-G])([#b]*)(.*?)(?:/([A-G][#b]*))?$")
_DEGREE = re.compile(r"^([#b]*)([1-7])(.*?)(?:/([#b]*[1-7]))?$")


@dataclass(frozen=True)
class Chord:
    name: str
    root: int               # pitch class 0..11
    intervals: tuple        # semitones above the root
    bass: int               # the pitch class to put lowest (the root, or the slash note)

    def pitch_classes(self):
        return [(self.root + i) % 12 for i in self.intervals]


def _acc(s):
    return sum(1 if a == "#" else -1 for a in s)


def key_root(key: str):
    """'C' → (0, major), 'Am' / 'A minor' → (9, minor)"""
    s = str(key).strip().translate(_SUP)
    m = re.match(r"^([A-Ga-g])([#b]*)\s*(.*)$", s)
    if not m:
        raise ValueError(f"not a key: {key!r} (write it like C, F#, Bb, Am)")
    rest = m.group(3).lower()
    minor = rest in ("m", "min", "minor")
    if rest not in ("", "maj", "major", "m", "min", "minor"):
        raise ValueError(f"not a key: {key!r} (write it like C, F#, Bb, Am)")
    return (_PC[m.group(1).upper()] + _acc(m.group(2))) % 12, minor


def parse_chord(token: str, key: str | None = None) -> Chord:
    """'Am7', 'F/A', 'Bbmaj7'; with a key, also degrees: '1', '6m', '57' (5 with a 7th), 'b7', '4/6'"""
    s = token.strip().translate(_SUP)
    m = _NAME.match(s)
    if m:
        root = (_PC[m.group(1)] + _acc(m.group(2))) % 12
        q = m.group(3)
        bass = (_PC[m.group(4)[0]] + _acc(m.group(4)[1:])) % 12 if m.group(4) else root
    else:
        m = _DEGREE.match(s)
        if not m:
            raise ValueError(f"not a chord: {token!r} (write names like C, G7, Am, F/A, or degrees like 1 5 6m 4 "
                             f"with a key)")
        if key is None:
            raise ValueError(f"chord {token!r} is a scale degree: the score (or section) needs a \"key\"")
        kr, minor = key_root(key)
        scale = _MINOR if minor else _MAJOR
        root = (kr + scale[int(m.group(2)) - 1] + _acc(m.group(1))) % 12
        q = m.group(3)
        if m.group(4):
            b = re.match(r"([#b]*)([1-7])", m.group(4))
            bass = (kr + scale[int(b.group(2)) - 1] + _acc(b.group(1))) % 12
        else:
            bass = root
    if q not in QUALITIES:
        raise ValueError(f"chord {token!r}: unknown kind {q!r} (known: m 7 maj7 m7 dim dim7 m7b5 aug sus2 sus4 "
                         f"7sus4 6 m6 add9 9 maj9 m9 5 ...)")
    return Chord(token, root, QUALITIES[q], bass)


def _bars(text):
    """the chord line → a list of bars, each a list of tokens (None = no chord); '%' repeats the bar before"""
    if isinstance(text, list):
        text = " ".join(t if isinstance(t, str) else "[" + " ".join(t) + "]" for t in text)
    s = str(text).replace("|", " ")
    out = []
    for m in re.finditer(r"\[([^\]]*)\]|(\S+)", s):
        if m.group(1) is not None:
            bar = m.group(1).replace(",", " ").split()
        else:
            tok = m.group(2)
            if tok == "%":
                if not out:
                    raise ValueError("'%' (repeat the bar) cannot be the first bar")
                out.append(list(out[-1]))
                continue
            bar = tok.split(",")
        out.append(bar)
    return out


def chord_timeline(text, key, beats_per_bar: float, bars: int):
    """the chord line over `bars` bars (it repeats if shorter): [(start_beat, length_beats, Chord or None)].
    One chord a bar; '[Am F]' or 'Am,F' splits a bar; '.' or '-' holds the chord before; 'N.C.' is silence."""
    line = _bars(text)
    if not line:
        raise ValueError("the chord line is empty")
    out = []
    for b in range(bars):
        bar = line[b % len(line)]
        step = beats_per_bar / len(bar)
        for i, tok in enumerate(bar):
            at = b * beats_per_bar + i * step
            if tok in (".", "-", "_"):
                if out:
                    s0, l0, c0 = out[-1]
                    out[-1] = (s0, l0 + step, c0)
                continue
            c = None if tok.upper() in ("N.C.", "NC", "N.C", "X") else parse_chord(tok, key)
            out.append((at, step, c))
    return out


def _above(n, pc):
    """the lowest note above n with pitch class pc"""
    m = n + 1
    return m + (pc - m) % 12


def voice(chord: Chord, center: int, spread: bool = False, prev=None):
    """the chord's notes close together around MIDI note `center`: the inversion whose middle is nearest, or, after
    `prev` (the notes of the chord before), the one that moves least while staying near the center (voice leading);
    spread drops the second note an octave (an open voicing)"""
    base = [(chord.root + i) % 12 for i in chord.intervals if i < 12]
    ext = [(chord.root + i) % 12 for i in chord.intervals if i >= 12]     # 9ths, 11ths, 13ths: above the rest
    best = None
    for inv in range(len(base)):
        order = base[inv:] + base[:inv]
        notes = [48 + order[0]]
        for pc in order[1:] + ext:
            notes.append(_above(notes[-1], pc))
        mid = (notes[0] + notes[-1]) / 2.0
        for o in (-12, 0, 12):
            cand = [x + round((center - mid) / 12.0) * 12 + o for x in notes]
            d = abs((cand[0] + cand[-1]) / 2.0 - center)
            if prev:
                if d > 7:
                    continue
                d = 0.5 * d + sum(min(abs(x - y) for y in prev) for x in cand) / len(cand)
            if best is None or d < best[0] - 1e-9:
                best = (d, cand)
    notes = best[1]
    if spread and len(notes) >= 3:
        notes = sorted([notes[1] - 12] + notes[:1] + notes[2:])
    return notes


def bass_note(chord: Chord, octave: int) -> int:
    """the chord's bass (its root, or the note after the slash) in `octave` (C2 = 36 starts octave 2)"""
    return chord.bass + 12 * (octave + 1)
