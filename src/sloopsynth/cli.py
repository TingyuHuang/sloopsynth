# SPDX-License-Identifier: GPL-3.0-only
"""sloopsynth: the SLOOP 3 synth engine on your computer."""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .audio import peak_db, resample, write_wav
from .engine import presets
from .render import render


def cmd_sounds(a):
    q = (a.query or "").upper()
    for p in presets():
        if q and q not in p.name and q != p.kind and q != p.engine:
            continue
        print(f"{p.name:12} {p.kind:6} {p.engine}")


def cmd_render(a):
    score = json.loads(Path(a.score).read_text(encoding="utf-8"))
    t0 = time.perf_counter()
    r = render(score)
    took = time.perf_counter() - t0
    x = resample(r.audio, r.rate, a.sr)
    out = Path(a.out or Path(a.score).with_suffix(".wav"))
    write_wav(out, x, a.sr, a.bits)
    secs = len(x) / a.sr
    info = {"wav": str(out), "seconds": round(secs, 3), "rate": a.sr, "bits": a.bits, "notes": r.notes,
            "peak_dbfs": round(peak_db(x), 2), "tracks": r.sounds, "render_seconds": round(took, 3),
            "speed": round(secs / took, 1) if took > 0 else None}
    print(json.dumps(info, ensure_ascii=False) if a.json else
          f"{out}: {secs:.2f} s, {r.notes} notes, peak {info['peak_dbfs']} dBFS, rendered {info['speed']}x real time")


def cmd_play(a):
    player = ["afplay"] if platform.system() == "Darwin" else ["aplay", "-q"]
    sys.exit(subprocess.call(player + [a.wav]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sloopsynth", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sounds", help="list the factory sounds and kits (optionally filtered)")
    s.add_argument("query", nargs="?")
    s.set_defaults(fn=cmd_sounds)
    r = sub.add_parser("render", help="render a score (JSON) to a WAV file")
    r.add_argument("score")
    r.add_argument("-o", "--out")
    r.add_argument("--sr", type=int, default=48000, help="sample rate of the WAV (default 48000)")
    r.add_argument("--bits", type=int, default=24, choices=(16, 24))
    r.add_argument("--json", action="store_true", help="print the result as JSON")
    r.set_defaults(fn=cmd_render)
    p = sub.add_parser("play", help="play a WAV file (afplay on a Mac)")
    p.add_argument("wav")
    p.set_defaults(fn=cmd_play)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"sloopsynth: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
