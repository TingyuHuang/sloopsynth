# SPDX-License-Identifier: GPL-3.0-only
"""A sound's parameters by name, in real units (ms, Hz, dB, 0..1), and their engine values.

Every engine shares the envelope, LFO, voice, insert and slicer values (engine/sound.c gb_sp, named as the FM-1 shows
them in fw/main.c SP_UI). Each engine has eight more of its own (E0..E7, app/engdesc.c): they are `engine.<label>`,
e.g. `engine.wave` on ANALOG; the one that is the engine's cutoff (or brightness) is also `filter.cutoff`, its
resonance `filter.resonance`. Values out of range are errors that say the range: nothing is clamped quietly.
"""
from __future__ import annotations

import ctypes
import difflib
import math
import re
from dataclasses import dataclass
from functools import lru_cache

from .engine import lib

# the engine's SP_* order (engine/engine.h)
SP = ["E0", "E1", "E2", "E3", "E4", "E5", "E6", "E7", "ATK", "DEC", "SUS", "REL", "EFLT", "EPIT", "ESHP", "TRIM",
      "LRATE", "LWAVE", "LPHASE", "LFADE", "LPIT", "LFLT", "LSHP", "LAMP", "LSYNC", "LTRIG", "LPOL", "ESYNC",
      "VOICE", "GLIDE", "GLMODE", "PRIO", "ALLOC", "DETUNE", "FTYPE", "DIST", "ITYPE", "IA", "IB", "IC", "IMIX",
      "SLCR", "SLPAT", "SLRATE", "SLDEPTH"]
_K = {n: i for i, n in enumerate(SP)}
# app/engdesc.h PF_*
PF_NUM, PF_PCT, PF_BI, PF_TIME, PF_HZ, PF_CUT, PF_SEMI, PF_CENT, PF_LIST, PF_DB = range(10)

# name, SP, how it reads, choices, what it does
_SHARED = [
    ("amp.attack", "ATK", "time", None, "volume envelope: attack"),
    ("amp.decay", "DEC", "time", None, "volume envelope: decay"),
    ("amp.sustain", "SUS", "pct", None, "volume envelope: sustain level"),
    ("amp.release", "REL", "time", None, "volume envelope: release"),
    ("env.filter", "EFLT", "bi", None, "how much the envelope opens (+) or closes (-) the filter"),
    ("env.pitch", "EPIT", "bi", None, "how much the envelope bends the pitch"),
    ("env.shape", "ESHP", "bi", None, "how much the envelope moves the engine's shape (timbre)"),
    ("env.sync", "ESYNC", "list", ["off", "on"], "envelope times in note values (tempo) instead of ms"),
    ("gain", "TRIM", "db", None, "the sound's own level"),
    ("lfo.rate", "LRATE", "lfo", None, "LFO speed (when lfo.sync is off)"),
    ("lfo.wave", "LWAVE", "list", ["sine", "triangle", "saw", "square", "random"], "LFO wave"),
    ("lfo.phase", "LPHASE", "pct", None, "LFO start phase"),
    ("lfo.fade", "LFADE", "time", None, "LFO fade-in time after a note starts"),
    ("lfo.pitch", "LPIT", "bi", None, "LFO depth on pitch (vibrato)"),
    ("lfo.filter", "LFLT", "bi", None, "LFO depth on the filter (wah)"),
    ("lfo.shape", "LSHP", "bi", None, "LFO depth on the engine's shape"),
    ("lfo.amp", "LAMP", "pct", None, "LFO depth on volume (tremolo)"),
    ("lfo.sync", "LSYNC", "list", ["off", "4bar", "2bar", "1bar", "1/2", "1/4", "1/8", "1/8t", "1/16", "1/16t", "1/32"],
     "LFO cycle locked to the tempo"),
    ("lfo.trigger", "LTRIG", "list", ["note", "free"], "LFO restarts at each note, or runs free"),
    ("lfo.polarity", "LPOL", "list", ["bipolar", "unipolar"], "LFO swings both ways, or only up"),
    ("voice.mode", "VOICE", "list", ["poly", "mono", "legato", "unison"], "chords, one note, one note gliding, stacked"),
    ("voice.glide", "GLIDE", "time", None, "portamento time (0 = off)"),
    ("voice.glide_mode", "GLMODE", "list", ["rate", "time"], "glide at a fixed rate, or in a fixed time"),
    ("voice.priority", "PRIO", "list", ["last", "low", "high"], "which note a mono voice plays"),
    ("voice.detune", "DETUNE", "pct", None, "unison spread"),
    ("filter.type", "FTYPE", "list", ["lowpass", "bandpass", "highpass"], "ANALOG's filter type"),
    ("drive", "DIST", "pct", None, "the track's distortion"),
    ("insert.type", "ITYPE", "list", ["off", "soft", "hard", "fold", "fuzz", "crush", "phaser", "flanger", "chorus"],
     "the track's insert effect"),
    ("insert.a", "IA", "pct", None, "insert value A (drive / bits / rate)"),
    ("insert.b", "IB", "pct", None, "insert value B (tone / rate / depth)"),
    ("insert.c", "IC", "pct", None, "insert value C (level / low-pass / feedback)"),
    ("insert.mix", "IMIX", "pct", None, "insert dry/wet"),
    ("slicer.mode", "SLCR", "list", ["off", "gate", "stutter"], "the track's rhythmic slicer"),
    ("slicer.pattern", "SLPAT", "num", None, "slicer pattern"),
    ("slicer.rate", "SLRATE", "list", ["1/8", "1/16", "1/32", "1/8t", "1/16t", "1/32t"], "slicer step"),
    ("slicer.depth", "SLDEPTH", "pct", None, "slicer depth"),
]
_PF_KIND = {PF_PCT: "pct", PF_TIME: "time", PF_CUT: "cut", PF_LIST: "list", PF_BI: "num", PF_SEMI: "semi",
            PF_CENT: "cent", PF_HZ: "lfo", PF_DB: "db"}
UNITS = {"time": "ms", "pct": "0..1", "bi": "-1..1", "db": "dB", "lfo": "Hz", "cut": "Hz", "semi": "semitones",
         "cent": "cents", "num": "number", "list": "choice"}


def _time_ms(v):
    return 10000.0 ** (v / 127.0)


def _lfo_hz(v):
    return 0.05 * 800.0 ** (v / 127.0)


def _cut_hz(v):
    return 30.0 * 533.0 ** (v / 127.0)


def _num(x, what):
    if isinstance(x, bool):
        raise ValueError(f"{what}: {x!r} is not a number")
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(str(x).strip())
    except ValueError:
        raise ValueError(f"{what}: {x!r} is not a number") from None


@dataclass(frozen=True)
class Param:
    name: str
    k: int                  # SP_* index
    kind: str               # time pct bi db lfo cut semi cent num list
    lo: int                 # the engine's range, in its own units
    hi: int
    default: int
    choices: tuple = ()
    help: str = ""

    @property
    def unit(self) -> str:
        return UNITS[self.kind]

    def range_text(self) -> str:
        if self.kind == "list":
            return " | ".join(self.choices)
        if self.kind == "bi":
            return "-1 .. 1"
        a, b = self.value(self.lo), self.value(self.hi)
        if self.kind in ("time", "lfo", "cut"):
            return f"{a:g} .. {b:g} {self.unit}"
        return f"{a:g} .. {b:g}" + (f" {self.unit}" if self.kind in ("db", "semi", "cent") else "")

    def value(self, v: int):
        """an engine value → its real unit"""
        if self.kind == "time":
            return 0.0 if self.k == _K["GLIDE"] and v == 0 else round(_time_ms(v), 1)
        if self.kind == "lfo":
            return round(_lfo_hz(v), 3)
        if self.kind == "cut":
            return round(_cut_hz(v))
        if self.kind == "pct":
            return round((v - self.lo) / (self.hi - self.lo), 3) if self.hi > self.lo else 0.0
        if self.kind == "bi":
            return round(v / 64.0, 3)
        if self.kind == "db":
            return v / 2.0
        if self.kind == "list":
            i = v - self.lo
            return self.choices[i] if 0 <= i < len(self.choices) else v
        return v

    def raw(self, x) -> int:
        """a real value (or a choice's name) → the engine value; out of range is an error that gives the range"""
        what = self.name
        bad = f"{what} = {x!r} is out of range ({self.range_text()})"
        if self.kind == "list":
            key = str(x).strip().lower()
            low = [c.lower() for c in self.choices]
            if key in low:
                return self.lo + low.index(key)
            for i, c in enumerate(low):         # numbers as choices: 0.5 is ".5", 2.0 is "2"
                try:
                    if float(c) == float(key):
                        return self.lo + i
                except ValueError:
                    pass
            raise ValueError(f"{what}: {x!r} is not a choice ({self.range_text()})")
        if self.kind in ("time", "lfo", "cut"):
            s = str(x).strip().lower() if isinstance(x, str) else None
            if s is not None:
                for suf, mul in (("khz", 1000.0), ("hz", 1.0), ("ms", 1.0), ("s", 1000.0)):
                    if s.endswith(suf):
                        x = float(s[: -len(suf)]) * mul
                        break
            u = _num(x, what)
            if self.kind == "time":
                if u == 0 and self.k == _K["GLIDE"]:
                    return 0
                f, lo_u, hi_u = (lambda m: 127.0 * math.log10(max(m, 1e-9)) / 4.0), _time_ms(self.lo), _time_ms(self.hi)
            elif self.kind == "lfo":
                f, lo_u, hi_u = (lambda h: 127.0 * math.log(max(h, 1e-9) / 0.05) / math.log(800.0)), _lfo_hz(self.lo), _lfo_hz(self.hi)
            else:
                f, lo_u, hi_u = (lambda h: 127.0 * math.log(max(h, 1e-9) / 30.0) / math.log(533.0)), _cut_hz(self.lo), _cut_hz(self.hi)
            if not lo_u * 0.97 <= u <= hi_u * 1.03:
                raise ValueError(bad)
            return min(self.hi, max(self.lo, int(round(f(u)))))
        if isinstance(x, str) and x.strip().endswith("%"):
            x = float(x.strip()[:-1]) / 100.0
        elif isinstance(x, str) and x.strip().lower().endswith("db"):
            x = x.strip()[:-2]
        u = _num(x, what)
        if self.kind == "pct":
            if not 0.0 <= u <= 1.0:
                raise ValueError(bad)
            return self.lo + int(round(u * (self.hi - self.lo)))
        if self.kind == "bi":
            if not -1.0 <= u <= 1.0:
                raise ValueError(bad)
            return max(-64, min(63, int(round(u * 64))))
        if self.kind == "db":
            v = int(round(u * 2))
        else:
            v = int(round(u))
        if not self.lo <= v <= self.hi:
            raise ValueError(bad)
        return v


def _range(e, k):
    r = (ctypes.c_int * 3)()
    lib().ss_param_range(e, k, r)
    return r[0], r[1], r[2]


@lru_cache(maxsize=None)
def params_for(engine: int) -> dict[str, Param]:
    """every named parameter of a sound on engine `engine` (its index)"""
    L = lib()
    out: dict[str, Param] = {}
    for k in range(8):
        label = (L.ss_param_label(engine, k) or b"").decode()
        lo, hi, d = _range(engine, k)
        if not label or hi <= lo:
            continue
        fmt = L.ss_param_format(engine, k)
        kind = _PF_KIND.get(fmt, "num")
        ch = tuple(L.ss_param_choice(engine, k, i).decode() for i in range(L.ss_param_nchoices(engine, k)))
        if kind == "list" and not ch:
            kind = "num"
        name = "engine." + re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
        out[name] = Param(name, k, kind, lo, hi, d, ch, f"{L.ss_engine_name(engine).decode()} {label}")
    for alias, k in (("filter.cutoff", L.ss_engine_cut(engine)), ("filter.resonance", L.ss_engine_res(engine))):
        for p in list(out.values()):
            if k >= 0 and p.k == k:
                out[alias] = Param(alias, p.k, p.kind, p.lo, p.hi, p.default, p.choices, f"= {p.name}")
    for name, sp, kind, ch, help_ in _SHARED:
        k = _K[sp]
        lo, hi, d = _range(engine, k)
        out[name] = Param(name, k, kind, lo, hi, d, tuple(ch or ()), help_)
    return out


def find_param(engine: int, name: str, sound: str = "") -> Param:
    ps = params_for(engine)
    key = name.strip().lower()
    if key in ps:
        return ps[key]
    close = difflib.get_close_matches(key, list(ps), n=4, cutoff=0.5)
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    raise ValueError(f"{sound + ' has no' if sound else 'no'} parameter {name!r}.{hint} "
                     f"(`sloopsynth describe {sound or '<sound>'}` lists them)")
