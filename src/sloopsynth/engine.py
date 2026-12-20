# SPDX-License-Identifier: GPL-3.0-only
"""ctypes binding to libsloopsynth (csrc/sloopsynth.c): the SLOOP 3 synth engine, one per process."""
from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

_DIR = Path(__file__).parent / "_lib"
_NAME = {"darwin": "libsloopsynth.dylib", "win32": "sloopsynth.dll"}.get(sys.platform, "libsloopsynth.so")


@dataclass(frozen=True)
class Preset:
    index: int      # the firmware's index (app/preset_data.c)
    name: str       # e.g. "RHODES"
    kind: str       # BASS KEYS ORGAN PAD LEAD PLUCK STAB VOICE FX KIT
    engine: str     # ANALOG DIGITAL ... DRUM


@lru_cache(maxsize=1)
def lib() -> ctypes.CDLL:
    path = _DIR / _NAME
    if not path.exists():
        raise RuntimeError(f"{path} is missing: run `make` in the sloopsynth repository first")
    L = ctypes.CDLL(str(path))
    i, f, s, p = ctypes.c_int, ctypes.c_float, ctypes.c_char_p, ctypes.c_void_p
    sig = {
        "ss_version": (i, []), "ss_block": (i, []), "ss_rate": (f, []), "ss_tracks": (i, []),
        "ss_load_bank": (i, [p, i]), "ss_reset": (None, [f]),
        "ss_preset_count": (i, []), "ss_preset_name": (s, [i]), "ss_preset_kind": (i, [i]),
        "ss_preset_engine": (i, [i]), "ss_kind_name": (s, [i]), "ss_engine_name": (s, [i]),
        "ss_track_preset": (i, [i, i]), "ss_track_param": (i, [i, i, i]), "ss_track_param_get": (f, [i, i]),
        "ss_track_mix": (None, [i, f, f, f, f, f]), "ss_master": (None, [f]),
        "ss_note_on": (None, [i, i, f]), "ss_note_off": (None, [i, i]), "ss_bend": (None, [i, f]),
        "ss_all_off": (None, []), "ss_voices": (i, []), "ss_render": (None, [p, i]),
        "ss_param_range": (i, [i, i, ctypes.POINTER(i)]), "ss_param_label": (s, [i, i]), "ss_param_format": (i, [i, i]),
        "ss_param_nchoices": (i, [i, i]), "ss_param_choice": (s, [i, i, i]), "ss_engine_cut": (i, [i]),
        "ss_engine_res": (i, [i]), "ss_engine_count": (i, []), "ss_track_engine": (i, [i]),
    }
    for name, (res, args) in sig.items():
        fn = getattr(L, name)
        fn.restype, fn.argtypes = res, args
    bank = (_DIR / "samples.bin").read_bytes()
    if L.ss_load_bank(bank, len(bank)) != 0:
        raise RuntimeError("the sample bank (samples.bin) was not accepted by the engine")
    return L


@lru_cache(maxsize=1)
def presets() -> tuple[Preset, ...]:
    L = lib()
    out = []
    for k in range(L.ss_preset_count()):
        out.append(Preset(k, L.ss_preset_name(k).decode(), L.ss_kind_name(L.ss_preset_kind(k)).decode(),
                          L.ss_engine_name(L.ss_preset_engine(k)).decode()))
    return tuple(out)


@lru_cache(maxsize=None)
def engine_index(name: str) -> int:
    L = lib()
    for e in range(L.ss_engine_count()):
        if L.ss_engine_name(e).decode() == name:
            return e
    raise ValueError(f"unknown engine {name!r}")


def find_preset(name: str) -> Preset:
    key = name.strip().upper()
    for p in presets():
        if p.name == key:
            return p
    close = [p.name for p in presets() if key in p.name]
    hint = f" Did you mean: {', '.join(close[:8])}?" if close else " Run `sloopsynth sounds` for the list."
    raise ValueError(f"unknown sound {name!r}.{hint}")


class Engine:
    """The engine itself. Tracks are 0..7; a track plays nothing until it is given a sound."""

    def __init__(self, bpm: float = 120.0):
        self.L = lib()
        self.rate = float(self.L.ss_rate())
        self.block = int(self.L.ss_block())
        self.tracks = int(self.L.ss_tracks())
        self.L.ss_reset(float(bpm))

    def sound(self, track: int, name: str) -> Preset:
        p = find_preset(name)
        if self.L.ss_track_preset(track, p.index) != 0:
            raise ValueError(f"track {track}: could not take {name}")
        return p

    def mix(self, track: int, level=0.7, pan=0.0, reverb=0.0, delay=0.0, chorus=0.0):
        """level 0..1, pan -1 (left) .. 1 (right), sends 0..1. A sound's own sends are replaced only when given."""
        self.L.ss_track_mix(track, level, (pan + 1.0) / 2.0, reverb, delay, chorus)

    def engine_of(self, track: int) -> int:
        return int(self.L.ss_track_engine(track))

    def set_raw(self, track: int, k: int, v: int):
        """a parameter (SP_* k) in the engine's own units"""
        self.L.ss_track_param(track, k, int(v))

    def get_raw(self, track: int, k: int, lo: int, hi: int) -> int:
        x = float(self.L.ss_track_param_get(track, k))
        return min(hi, max(lo, lo + int(x * (hi - lo) + 0.5)))

    def note_on(self, track: int, note: int, vel: float = 0.8):
        self.L.ss_note_on(track, note, vel)

    def note_off(self, track: int, note: int):
        self.L.ss_note_off(track, note)

    def render_blocks(self, n: int) -> np.ndarray:
        """n blocks: float32 array (n * block, 2)."""
        buf = np.empty((n * self.block, 2), dtype=np.float32)
        if n:
            self.L.ss_render(buf.ctypes.data, n)
        return buf
