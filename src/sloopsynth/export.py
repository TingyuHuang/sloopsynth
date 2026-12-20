# SPDX-License-Identifier: GPL-3.0-only
"""A score → the files a video editor wants: the mix (and stems) as WAV at the video's rate, at a set loudness,
with a fade-out, a MIDI file, the music put into the video, and a .render.json record beside the WAV to make it again."""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from . import __version__
from .audio import fade_out, loudness, normalize, peak_db, resample, true_peak_db, write_wav
from .render import render
from .score import plan

DEFAULT_LUFS = -16.0
CEILING = -1.0


def export(score: dict, out, sr: int = 48000, bits: int = 24, lufs: float | None = DEFAULT_LUFS,
           stems: bool = False, midi=None, mux=None, source: str | None = None) -> dict:
    """render `score` to the WAV `out` and the rest; → a summary (also written as <out>.json)"""
    out = Path(out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    p = plan(score)
    r = render(p)
    took = time.perf_counter() - t0
    x = resample(r.audio, r.rate, sr)
    gain = 0.0
    if lufs is not None:
        x, gain = normalize(x, sr, lufs, CEILING)
    if p.fade:
        x = fade_out(x, sr, p.fade)
    write_wav(out, x, sr, bits)
    info = {
        "wav": str(out), "seconds": round(len(x) / sr, 3), "rate": sr, "bits": bits,
        "lufs": round(float(loudness(x, sr)), 1), "true_peak_dbtp": round(float(true_peak_db(x, sr)), 2),
        "peak_dbfs": round(float(peak_db(x)), 2), "gain_db": round(float(gain), 2), "fade_seconds": round(p.fade, 3),
        "tempo": p.tempo, "meter": p.meter, "notes": r.notes,
        "tracks": {n: t.sound for n, t in p.tracks.items()},
        "sections": [{"name": n, "bar": b, "at": round(s, 3)} for n, s, b in p.sections],
        "markers": p.markers, "warnings": list(p.warnings),
        "render_seconds": round(took, 3), "speed": round(len(x) / sr / took, 1) if took > 0 else None,
    }
    if stems:
        info["stems"] = {}
        for name in p.tracks:
            y = resample(render(p, only=name).audio, r.rate, sr) * np.float32(10 ** (gain / 20.0))
            if p.fade:
                y = fade_out(y, sr, p.fade)
            path = out.with_name(f"{out.stem}.{name}{out.suffix}")
            if np.abs(y).max() >= 1.0:
                info["warnings"].append(f"stem {name!r} clips at this loudness: render with a lower --lufs")
            write_wav(path, y, sr, bits)
            info["stems"][name] = {"wav": str(path), "lufs": round(float(loudness(y, sr)), 1)}
    if midi:
        from .midi import write_midi
        info["midi"] = str(write_midi(p, Path(midi).expanduser()))
    if mux:
        from .video import mux as do_mux
        v = Path(mux).expanduser()
        info["video"] = str(do_mux(v, out, out.with_name(f"{v.stem}.music{v.suffix or '.mp4'}")))
    record = dict(info, sloopsynth=__version__, source=source, score=score)
    rec = out.with_name(out.stem + ".render.json")        # (never song.json: that may be the score itself)
    rec.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    info["record"] = str(rec)
    return info
