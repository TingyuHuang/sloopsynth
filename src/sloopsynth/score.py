# SPDX-License-Identifier: GPL-3.0-only
"""A score (JSON) → a plan: every note and every parameter change, in seconds, on named tracks.

The score's parts (see README "Score format"):
  tracks      name → sound or kit, level, pan, sends, octave/transpose, named parameters, notes (from the song's start)
  sections    in order, each with bars, repeat, chords, and parts: per track, notes (from the section's start), a style
              that plays the chords (block strum arp root root5 octave) to a rhythm grid, or a drum pattern
  automation  a parameter (or level, pan, a send) moving from one value to another over a stretch of time
"""
from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field

from .chords import bass_note, chord_timeline, voice
from .engine import engine_index, find_preset
from .notes import Clock, drum_pad, note_number
from .params import find_param

DEFAULT_TAIL = 2.0
MIX_KEYS = {"level", "pan", "reverb", "delay", "chorus", "send.reverb", "send.delay", "send.chorus"}
TRACK_KEYS = MIX_KEYS | {"sound", "kit", "notes", "params", "octave", "transpose"}
CHORD_STYLES = ("block", "strum", "arp", "root", "root5", "octave")
STEP_VEL = {"x": 0.8, "X": 1.0, "o": 0.45, "O": 0.6}


@dataclass
class Track:
    name: str
    index: int              # engine track 0..7
    sound: str
    kind: str               # BASS KEYS ... KIT
    engine: int
    level: float = 0.7      # linear
    pan: float = 0.0        # -1 .. 1
    reverb: float = 0.0
    delay: float = 0.0
    chorus: float = 0.0
    octave: int = 0
    transpose: int = 0

    @property
    def drums(self) -> bool:
        return self.kind == "KIT"


@dataclass
class Note:
    at: float               # seconds
    length: float           # seconds
    track: str
    key: int                # MIDI note, or the drum pad 0..15 on a kit
    vel: float              # 0..1


@dataclass
class Change:
    at: float
    track: str
    what: str               # "param" or "mix"
    k: object               # SP index (param) or the mix field
    value: object           # engine value (param) or the mix value
    name: str = ""


@dataclass
class Plan:
    tempo: float
    meter: str
    clock: Clock
    tracks: dict = field(default_factory=dict)      # name → Track
    notes: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    sections: list = field(default_factory=list)    # (name, start seconds, start bar)
    length: float = 0.0
    bars: int = 0                                    # the sections' bars, all together
    fade: float = 0.0                                # seconds of fade-out at the end
    markers: list = field(default_factory=list)      # {"name", "asked", "at", "bar", "beat", "accent"}
    warnings: list = field(default_factory=list)


def level_of(x, what="level") -> float:
    """a level: 0..2 as a gain (0.7 is the default), or dB: '-6dB', or a negative number (-3 = -3 dB)"""
    if isinstance(x, str):
        s = x.strip().lower()
        if s.endswith("db"):
            return 10.0 ** (float(s[:-2]) / 20.0)
        x = float(s)
    x = float(x)
    if x < 0:
        return 10.0 ** (x / 20.0)
    if x > 2.0:
        raise ValueError(f"{what} {x} is too high: use 0..2 (0.7 is the default) or dB like \"-6dB\"")
    return x


def _unit(x, what, lo=0.0, hi=1.0):
    v = float(x)
    if not lo <= v <= hi:
        raise ValueError(f"{what} = {x!r} is out of range ({lo:g} .. {hi:g})")
    return v


def _mix_value(key, v, what):
    key = key.replace("send.", "")
    if key == "level":
        return key, level_of(v, what)
    if key == "pan":
        return key, _unit(v, what, -1.0, 1.0)
    return key, _unit(v, what)


# ---------------------------------------------------------------- grids ("x..x-..." , "1 . 3 .", "x...|x.x.")

def parse_grid(text):
    """a rhythm grid → bars of steps; a step is ('hit', vel), ('hold',) or ('rest',).
    x hit, X accent, o ghost, any digit or letter a hit; - or _ or = holds the note before; . rest.
    '|' separates bars; a bar's steps share the bar evenly. Spaces separate steps when the bar has any."""
    bars = []
    for seg in str(text).split("|"):
        seg = seg.strip()
        if not seg:
            continue
        toks = seg.split() if " " in seg else list(seg)
        steps = []
        for t in toks:
            if t in (".", "·"):
                steps.append(("rest",))
            elif t in ("-", "_", "="):
                steps.append(("hold",))
            else:
                steps.append(("hit", STEP_VEL.get(t, 0.8)))
        bars.append(steps)
    if not bars:
        raise ValueError(f"empty rhythm grid {text!r}")
    return bars


def grid_hits(text, bars: int, beats_per_bar: float, swing: float = 0.0):
    """[(start_beat, length_beats, vel)] over `bars` bars (the grid repeats); swing delays every other step"""
    g = parse_grid(text)
    out = []
    for b in range(bars):
        steps = g[b % len(g)]
        n = len(steps)
        step = beats_per_bar / n
        i = 0
        while i < n:
            s = steps[i]
            if s[0] == "hit":
                j = i + 1
                while j < n and steps[j][0] == "hold":
                    j += 1
                at = b * beats_per_bar + i * step + (swing * step if i % 2 else 0.0)
                out.append((at, (j - i) * step, s[1]))
                i = j
            else:
                i += 1
    return out


def parse_pattern(p):
    """a drum pattern: {"kick": "x...x...", ...} or "kick: x...x... snare: ....x..." → [(drum, grid)]"""
    if isinstance(p, dict):
        return list(p.items())
    s = str(p)
    found = list(re.finditer(r"([A-Za-z][A-Za-z0-9 \-]*?)\s*:\s*", s))
    if not found:
        raise ValueError(f"drum pattern {p!r}: write it like \"kick: x...x... snare: ....x...\"")
    out = []
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(s)
        out.append((m.group(1).strip(), s[m.end():end].strip()))
    return out


# ---------------------------------------------------------------- the plan

class _Builder:
    def __init__(self, score: dict):
        if not isinstance(score, dict):
            raise ValueError("the score must be a JSON object")
        self.score = score
        self.tempo = float(score.get("tempo", 120))
        if not 20 <= self.tempo <= 400:
            raise ValueError(f"tempo {self.tempo} is out of range (20 .. 400)")
        self.meter = str(score.get("meter", "4/4"))
        self.clock = Clock(self.tempo, self.meter)
        self.key = score.get("key")
        self.plan = Plan(self.tempo, self.meter, self.clock)
        self.rng = random.Random(int(score.get("seed", 1)))

    def beats(self, b):
        return b * self.clock.beat

    # tracks
    def tracks(self):
        tr = self.score.get("tracks") or {}
        if not isinstance(tr, dict) or not tr:
            raise ValueError("the score has no tracks (\"tracks\": {\"name\": {\"sound\": ...}})")
        if len(tr) > 8:
            raise ValueError(f"at most 8 tracks; the score has {len(tr)}")
        for i, (name, spec) in enumerate(tr.items()):
            spec = spec or {}
            sound = spec.get("sound") or spec.get("kit")
            if not sound:
                raise ValueError(f"track {name!r} has no sound (\"sound\": \"RHODES\", or \"kit\": \"ACOUSTIC\")")
            p = find_preset(sound)
            t = Track(name, i, p.name, p.kind, engine_index(p.engine))
            t.octave, t.transpose = int(spec.get("octave", 0)), int(spec.get("transpose", 0))
            self.plan.tracks[name] = t
            for k, v in spec.items():
                if k in MIX_KEYS:
                    f, val = _mix_value(k, v, f"track {name!r} {k}")
                    setattr(t, f, val)
                elif k in TRACK_KEYS:
                    continue
                else:
                    self.param(0.0, t, k, v)
            for k, v in (spec.get("params") or {}).items():
                self.param(0.0, t, k, v)
            for n in self.notes_list(spec.get("notes") or [], t, 0.0, f"track {name!r}"):
                self.plan.notes.append(n)

    def track(self, name, where):
        if name not in self.plan.tracks:
            raise ValueError(f"{where}: no track {name!r} (the tracks are: {', '.join(self.plan.tracks)})")
        return self.plan.tracks[name]

    def param(self, at, t: Track, name, value):
        if name in MIX_KEYS:
            f, val = _mix_value(name, value, f"track {t.name!r} {name}")
            self.plan.changes.append(Change(at, t.name, "mix", f, val, name))
            return
        try:
            p = find_param(t.engine, name, t.sound)
            raw = p.raw(value)
        except ValueError as e:
            raise ValueError(f"track {t.name!r}: {e}") from None
        self.plan.changes.append(Change(at, t.name, "param", p.k, raw, p.name))

    def pitch(self, t: Track, what):
        if t.drums:
            return drum_pad(what)
        n = note_number(what) + 12 * t.octave + t.transpose
        if not 0 <= n <= 127:
            raise ValueError(f"{what!r} moved by the track's octave/transpose is outside MIDI 0..127")
        return n

    def notes_list(self, notes, t: Track, offset: float, where):
        out = []
        if not isinstance(notes, list):
            raise ValueError(f"{where}: notes must be a list of [start, note, length?, velocity?]")
        for k, n in enumerate(notes):
            try:
                if isinstance(n, dict):
                    n = [n.get("at"), n.get("note") or n.get("drum"), n.get("length", "0.25b"), n.get("vel", 0.8)]
                at, what = n[0], n[1]
                dur = n[2] if len(n) > 2 and n[2] is not None else "0.25b"
                vel = float(n[3]) if len(n) > 3 else 0.8
                vel = vel / 127.0 if vel > 1.0 else vel
                start, length = self.clock.at(at) + offset, self.clock.length(dur)
                keys = what if isinstance(what, list) else [what]        # ["C4", "E4", "G4"]: a chord at once
                for w in keys:
                    out.append(Note(start, max(length, 0.005), t.name, self.pitch(t, w), vel))
            except (ValueError, IndexError, TypeError) as e:
                raise ValueError(f"{where}, note {k + 1} {n!r}: {e}") from None
        return out

    # sections
    def section_list(self):
        secs = self.score.get("sections")
        if not secs:
            return []
        if isinstance(secs, dict):          # named sections, played in the order "form" gives
            form = self.score.get("form")
            if not form:
                raise ValueError("\"sections\" is an object: add \"form\": [\"A\", \"A\", \"B\"] (the order to play)")
            if isinstance(form, str):
                form = form.split()
            out = []
            for f in form:
                m = re.match(r"^(.+?)(?:\s*[x*]\s*(\d+))?$", str(f).strip())
                name, rep = m.group(1), int(m.group(2) or 1)
                if name not in secs:
                    raise ValueError(f"form: no section {name!r} (the sections are: {', '.join(secs)})")
                out.append(dict(secs[name], name=name, repeat=rep * int(secs[name].get("repeat", 1))))
            return out
        named, out = {}, []
        for i, s in enumerate(secs):
            if "use" in s:                  # {"use": "A"}: play section A again
                if s["use"] not in named:
                    raise ValueError(f"section {i + 1}: \"use\": {s['use']!r} names no earlier section")
                s = dict(named[s["use"]], **{"repeat": 1, **{k: v for k, v in s.items() if k != "use"}})
            s = dict(s)
            s.setdefault("name", f"{i + 1}")
            named[s["name"]] = s
            out.append(s)
        return out

    def section_bars(self, s, key):
        if "bars" in s:
            return int(s["bars"])
        if s.get("chords"):
            from .chords import _bars
            return len(_bars(s["chords"]))
        end = 0.0
        bpb = self.clock.beats_per_bar
        for part in (s.get("parts") or {}).values():
            for n in (part or {}).get("notes") or []:
                end = max(end, self.clock.at(n[0] if isinstance(n, list) else n.get("at")) / self.clock.beat / bpb)
            if (part or {}).get("rhythm") or (part or {}).get("pattern"):
                end = max(end, 1)
        return max(1, math.ceil(end + 1e-9))

    def sections(self):
        bar = 0
        bpb = self.clock.beats_per_bar
        for i, s in enumerate(self.section_list()):
            where = f"section {s.get('name', i + 1)!r}"
            key = s.get("key", self.key)
            bars = self.section_bars(s, key)
            reps = int(s.get("repeat", 1))
            if bars < 1 or reps < 1:
                raise ValueError(f"{where}: bars and repeat must be 1 or more")
            for r in range(reps):
                start_b = bar * bpb
                start = self.beats(start_b)
                self.plan.sections.append((str(s.get("name", i + 1)), start, bar + 1))
                try:
                    tl = chord_timeline(s["chords"], key, bpb, bars) if s.get("chords") else None
                except ValueError as e:
                    raise ValueError(f"{where}: {e}") from None
                for name, part in (s.get("parts") or {}).items():
                    self.part(self.track(name, where), part or {}, tl, start, start_b, bars, key,
                              f"{where}, part {name!r}")
                bar += bars
        self.plan.bars = bar

    def part(self, t: Track, part, tl, start, start_b, bars, key, where):
        bpb = self.clock.beats_per_bar
        for k, v in (part.get("params") or {}).items():
            self.param(start, t, k, v)
        vel0 = float(part.get("velocity", 1.0))
        vel0 = vel0 / 127.0 if vel0 > 1.0 else vel0
        self.plan.notes += self.notes_list(part.get("notes") or [], t, start, where)
        swing = float(part.get("swing", self.score.get("swing", 0.0)))
        if "pattern" in part:
            if not t.drums:
                raise ValueError(f"{where}: \"pattern\" is for a kit; track {t.name!r} plays {t.sound}")
            for drum, grid in parse_pattern(part["pattern"]):
                try:
                    pad = drum_pad(drum)
                    hits = grid_hits(grid, bars, bpb, swing)
                except ValueError as e:
                    raise ValueError(f"{where}: {e}") from None
                for at, ln, v in hits:
                    self.plan.notes.append(Note(self.beats(start_b + at), self.beats(ln), t.name, pad, v * vel0))
        style = part.get("style")
        if style is None:
            return
        if style not in CHORD_STYLES:
            raise ValueError(f"{where}: unknown style {style!r} (use one of: {', '.join(CHORD_STYLES)})")
        if t.drums:
            raise ValueError(f"{where}: a kit cannot play chords")
        if "chords" in part:
            tl = chord_timeline(part["chords"], key, bpb, bars)
        if tl is None:
            raise ValueError(f"{where}: style {style!r} needs \"chords\" in the section (or the part)")
        bassy = style in ("root", "root5", "octave")
        octave = int(part.get("octave", 2 if bassy else 4))
        center = 12 * (octave + 1) + 7
        tr = int(part.get("transpose", 0)) + 12 * t.octave + t.transpose
        if part.get("rhythm"):
            hits = grid_hits(part["rhythm"], bars, bpb, swing)
        elif style == "arp":
            hits = grid_hits("x" * 8 if bpb == 4 else "x" * int(bpb * 2), bars, bpb, swing)
        else:
            hits = [(a, ln, 0.8) for a, ln, c in tl]
        gate = float(part.get("gate", 1.0))
        spacing = self.clock.length(part.get("strum", "15ms")) if style == "strum" else 0.0
        mode = str(part.get("arp", "up")).lower()
        octs = int(part.get("arp_octaves", 1))
        prev, last_chord, seq_i, alt = None, None, 0, 0
        voiced = {}

        def notes_of(seg_i, c):
            nonlocal prev
            if seg_i not in voiced:
                voiced[seg_i] = voice(c, center, bool(part.get("spread")), prev if part.get("lead", True) else None)
                prev = voiced[seg_i]
            return voiced[seg_i]

        for at, ln, v in hits:
            end = at + ln
            for si, (ca, cl, c) in enumerate(tl):        # every chord the hit overlaps
                s0, s1 = max(at, ca), min(end, ca + cl)
                if s1 <= s0 + 1e-9 or c is None:
                    continue
                if si != last_chord:
                    seq_i, alt, last_chord = 0, 0, si
                vel = v * vel0 * (1.0 if abs(s0 - at) < 1e-9 else 0.85)
                t0, dur = self.beats(start_b + s0), self.beats(s1 - s0) * gate
                if style in ("block", "strum"):
                    ns = notes_of(si, c)
                    for j, n in enumerate(ns):
                        off = j * spacing
                        if off < dur:
                            self.plan.notes.append(Note(t0 + off, dur - off, t.name, n + tr, vel))
                elif style == "arp":
                    ns = notes_of(si, c)
                    ns = [n + 12 * o for o in range(octs) for n in ns]
                    if mode == "down":
                        ns = ns[::-1]
                    elif mode == "updown" and len(ns) > 2:
                        ns = ns + ns[-2:0:-1]
                    n = self.rng.choice(ns) if mode == "random" else ns[seq_i % len(ns)]
                    seq_i += 1
                    self.plan.notes.append(Note(t0, dur, t.name, n + tr, vel))
                else:
                    b = bass_note(c, octave)
                    if style == "root5" and alt % 2:
                        b = c.root + 12 * (octave + 1) + 7
                    elif style == "octave" and alt % 2:
                        b += 12
                    alt += 1
                    self.plan.notes.append(Note(t0, dur, t.name, b + tr, vel))

    # automation
    def automation(self):
        for i, a in enumerate(self.score.get("automation") or []):
            where = f"automation {i + 1}"
            path = a.get("path") or ""
            tname, name = a.get("track"), a.get("param")
            if path:
                m = re.match(r"^track\.([^.]+)\.(.+)$", path)
                if not m:
                    raise ValueError(f"{where}: path {path!r} should look like track.<name>.<parameter>")
                tname, name = m.group(1), m.group(2)
            t = self.track(tname, where)
            vals = a.get("values")
            if not isinstance(vals, list) or len(vals) < 2:
                raise ValueError(f"{where}: \"values\": [from, to] (two or more values, spread evenly)")
            t0, t1 = self.clock.at(a.get("from", "1.1")), self.clock.at(a["to"])
            if t1 <= t0:
                raise ValueError(f"{where}: \"to\" must come after \"from\"")
            mix = name in MIX_KEYS
            p = None if mix else find_param(t.engine, name, t.sound)
            nums = []
            for v in vals:
                if mix:
                    nums.append(_mix_value(name, v, f"{where} {name}")[1])
                else:
                    nums.append(p.raw(v))
            steps = max(2, int((t1 - t0) / 0.01))
            last = None
            for j in range(steps + 1):
                x = j / steps * (len(nums) - 1)
                i0 = min(int(x), len(nums) - 2)
                f = x - i0
                v = nums[i0] + (nums[i0 + 1] - nums[i0]) * f   # engine units are already log for times and Hz
                v = v if mix else int(round(v))
                if v != last:
                    at = t0 + (t1 - t0) * j / steps
                    if mix:
                        self.plan.changes.append(Change(at, t.name, "mix", name.replace("send.", ""), v, name))
                    else:
                        self.plan.changes.append(Change(at, t.name, "param", p.k, v, p.name))
                    last = v

    def length(self):
        L = self.score.get("length")
        last = max([n.at + n.length for n in self.plan.notes], default=0.0)
        end_sections = 0.0
        if self.plan.sections:
            s = self.section_list()
            total_bars = sum(self.section_bars(x, x.get("key", self.key)) * int(x.get("repeat", 1)) for x in s)
            end_sections = self.beats(total_bars * self.clock.beats_per_bar)
        if L is None:
            return max(last, end_sections) + float(self.score.get("tail", DEFAULT_TAIL))
        if isinstance(L, dict):
            if "video" in L:
                from .video import duration
                return duration(L["video"])
            if "seconds" in L:
                return float(L["seconds"])
            if "bars" in L:
                return self.beats(float(L["bars"]) * self.clock.beats_per_bar)
            raise ValueError("\"length\": {\"seconds\": 42}, {\"bars\": 16} or {\"video\": \"clip.mp4\"}")
        if isinstance(L, (int, float)):
            return float(L)
        s = str(L).strip().lower()
        return self.clock.length(L) if not s.endswith("s") or s.endswith("bars") else float(s[:-1])


    def markers(self):
        """moments in the video (a cut, a logo): each lands on the nearest beat (or bar), an accent there plays a
        kick and a crash on the first kit"""
        kit = next((t for t in self.plan.tracks.values() if t.drums), None)
        bpb = self.clock.beats_per_bar
        for i, m in enumerate(self.score.get("markers") or []):
            if not isinstance(m, dict) or "at" not in m:
                raise ValueError(f"marker {i + 1}: write it like {{\"at\": \"12.4s\", \"name\": \"logo\", \"accent\": true}}")
            asked = self.clock.at(m["at"])
            snap = str(m.get("snap", "beat")).lower()
            unit = {"beat": 1.0, "bar": bpb, "half": 0.5, "8th": 0.5, "16th": 0.25, "none": 0.0}.get(snap)
            if unit is None:
                raise ValueError(f"marker {i + 1}: snap {snap!r}: use beat, bar, half, 16th or none")
            beats = asked / self.clock.beat
            if unit:
                beats = round(beats / unit) * unit
            at = beats * self.clock.beat
            name = str(m.get("name", f"marker {i + 1}"))
            self.plan.markers.append({"name": name, "asked": round(asked, 3), "at": round(at, 3),
                                      "bar": int(beats // bpb) + 1, "beat": round(beats % bpb + 1, 3),
                                      "accent": bool(m.get("accent"))})
            if m.get("accent"):
                if kit is None:
                    self.plan.warnings.append(f"marker {name!r}: an accent needs a kit track; none was played")
                    continue
                for d in m.get("hit", ["kick", "crash"]):
                    self.plan.notes.append(Note(at, 0.25 * self.clock.beat, kit.name, drum_pad(d), 1.0))

    def fade(self):
        f = self.score.get("fade")
        if f is None:       # a set length (a video's) ends where the video ends: a short fade-out, not a cut
            return min(2.0, 0.1 * self.plan.length) if "length" in self.score else 0.0
        return self.clock.length(f) if isinstance(f, str) else float(f)


def plan(score: dict) -> Plan:
    """check a score and work out every note and change; errors say where and how to fix"""
    b = _Builder(score)
    b.tracks()
    b.sections()
    b.automation()
    b.plan.length = b.length()
    b.markers()
    b.plan.fade = b.fade()
    b.plan.notes.sort(key=lambda n: (n.at, n.track, n.key))
    b.plan.changes.sort(key=lambda c: c.at)
    return b.plan
