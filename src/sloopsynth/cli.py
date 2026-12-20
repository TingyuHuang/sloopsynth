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
from .engine import Engine, engine_index, find_preset, presets
from .params import params_for
from .render import render
from .score import plan


def load_score(path, mapping=None):
    """a score from a .json file, or from a .mid file (with an optional mapping of its parts to sounds)"""
    path = Path(path)
    if path.suffix.lower() in (".mid", ".midi"):
        from .midi import read_midi
        return read_midi(path, mapping)
    if mapping:
        raise ValueError("--map is for MIDI files")
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_sounds(a):
    q = (a.query or "").upper()
    for p in presets():
        if q and q not in p.name and q != p.kind and q != p.engine:
            continue
        print(f"{p.name:12} {p.kind:6} {p.engine}")


def cmd_render(a):
    score = load_score(a.score, a.map)
    t0 = time.perf_counter()
    r = render(score)
    if a.midi:
        from .midi import write_midi
        write_midi(r.plan, a.midi)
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


def cmd_describe(a):
    p = find_preset(a.sound)
    e = engine_index(p.engine)
    eng = Engine()
    eng.sound(0, p.name)
    rows = []
    for name, q in params_for(e).items():
        rows.append({"name": name, "value": q.value(eng.get_raw(0, q.k, q.lo, q.hi)), "unit": q.unit,
                     "range": q.range_text(), "about": q.help})
    if a.json:
        print(json.dumps({"sound": p.name, "kind": p.kind, "engine": p.engine, "params": rows}, ensure_ascii=False))
        return
    print(f"{p.name}  ({p.kind}, engine {p.engine})")
    for r in rows:
        print(f"  {r['name']:18} {str(r['value']):>9}  {r['range']:<40} {r['about']}")


def cmd_check(a):
    p = plan(load_score(a.score, a.map))
    info = {"ok": True, "seconds": round(p.length, 3), "notes": len(p.notes), "changes": len(p.changes),
            "tracks": {n: t.sound for n, t in p.tracks.items()},
            "sections": [{"name": n, "bar": b, "at": round(s, 3)} for n, s, b in p.sections]}
    print(json.dumps(info, ensure_ascii=False) if a.json else
          f"ok: {info['seconds']} s, {info['notes']} notes, tracks: "
          + ", ".join(f"{n}={s}" for n, s in info["tracks"].items()))


def cmd_midi(a):
    from .midi import write_midi
    out = write_midi(plan(load_score(a.score)), a.out or Path(a.score).with_suffix(".mid"))
    print(out)


def cmd_from_midi(a):
    from .midi import read_midi
    score = read_midi(a.midi, a.map)
    text = json.dumps(score, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(a.out)
    else:
        print(text)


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
    r.add_argument("--midi", help="also write the notes as a MIDI file")
    r.add_argument("--map", help="for a MIDI file: its parts' sounds, e.g. \"1=bass:BASS GTR,10=drums:ACOUSTIC,3=skip\"")
    r.set_defaults(fn=cmd_render)
    d = sub.add_parser("describe", help="a sound's named parameters: value, range, what each does")
    d.add_argument("sound")
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_describe)
    c = sub.add_parser("check", help="check a score without rendering it")
    c.add_argument("score")
    c.add_argument("--map")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_check)
    m = sub.add_parser("midi", help="write a score's notes as a MIDI file")
    m.add_argument("score")
    m.add_argument("-o", "--out")
    m.set_defaults(fn=cmd_midi)
    f = sub.add_parser("from-midi", help="turn a MIDI file into a score (JSON) to edit")
    f.add_argument("midi")
    f.add_argument("-o", "--out")
    f.add_argument("--map", help="its parts' sounds, e.g. \"1=bass:BASS GTR,10=drums:ACOUSTIC,3=skip\"")
    f.set_defaults(fn=cmd_from_midi)
    p = sub.add_parser("play", help="play a WAV file (afplay on a Mac)")
    p.add_argument("wav")
    p.set_defaults(fn=cmd_play)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except (ValueError, KeyError, FileNotFoundError, OSError, json.JSONDecodeError) as e:
        print(f"sloopsynth: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
