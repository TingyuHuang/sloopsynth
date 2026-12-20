# SPDX-License-Identifier: GPL-3.0-only
"""sloopsynth: the SLOOP 3 synth engine on your computer."""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path

from . import __version__
from .engine import Engine, engine_index, find_preset, presets
from .params import params_for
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


def _lufs(v):
    return None if str(v).lower() in ("off", "none", "no") else float(v)


def cmd_render(a):
    from .export import export
    score = load_score(a.score, a.map)
    if a.video and "length" not in score:
        score = dict(score, length={"video": a.video})
    out = Path(a.out or Path(a.score).with_suffix(".wav"))
    info = export(score, out, a.sr, a.bits, _lufs(a.lufs), a.stems, a.midi, a.mux, source=str(a.score))
    if a.json:
        print(json.dumps(info, ensure_ascii=False))
        return
    print(f"{info['wav']}: {info['seconds']:.2f} s, {info['notes']} notes, {info['lufs']} LUFS, "
          f"true peak {info['true_peak_dbtp']} dBTP, rendered {info['speed']}x real time")
    for k in ("stems", "midi", "video"):
        if k in info:
            print(f"  {k}: " + (", ".join(v["wav"] for v in info[k].values()) if k == "stems" else info[k]))
    for m in info["markers"]:
        print(f"  marker {m['name']!r}: {m['asked']} s → {m['at']} s (bar {m['bar']} beat {m['beat']})")
    for w in info["warnings"]:
        print(f"  warning: {w}")


def cmd_audition(a):
    from .export import export
    from .tools import audition_score
    params = dict(kv.split("=", 1) for kv in a.param or [])
    out = Path(a.out or f"audition-{a.sound.replace(' ', '_').lower()}.wav")
    info = export(audition_score(a.sound, a.notes, params), out, lufs=-18.0)
    print(json.dumps(info, ensure_ascii=False) if a.json else f"{info['wav']}: {info['seconds']:.2f} s")
    if a.play:
        cmd_play(argparse.Namespace(wav=str(out)))


def cmd_analyze(a):
    from .analyze import analyze
    r = analyze(a.wav)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
        return
    per = r.pop("loudness_per_second")
    for k, v in r.items():
        print(f"{k:22} {v}")
    print(f"{'loudness_per_second':22} " + " ".join("-" if v is None else f"{v:.0f}" for v in per))


def cmd_fit(a):
    from .tools import fit
    from .video import duration
    if not (a.seconds or a.video):
        raise ValueError("give --seconds or --video")
    r = fit(load_score(a.score), a.seconds or duration(a.video))
    print(json.dumps(r, ensure_ascii=False) if a.json else "\n".join(f"{k:22} {v}" for k, v in r.items()))


def cmd_mcp(a):
    from .mcp_server import main as serve
    serve(a.out_dir)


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
    r.add_argument("--lufs", default="-16", help="loudness of the mix (default -16; 'off' leaves it as it comes)")
    r.add_argument("--stems", action="store_true", help="also one WAV per track, the same length and gain")
    r.add_argument("--video", help="a video: the music lasts as long (when the score sets no length)")
    r.add_argument("--mux", help="a video: also write a copy of it with the music as its sound")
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
    au = sub.add_parser("audition", help="a few seconds of one sound (a phrase, your notes, or a chord)")
    au.add_argument("sound")
    au.add_argument("--notes", help="'C4 E4 G4' in turn, '[C4 E4 G4]' together, or chords 'Am7 Fmaj7'")
    au.add_argument("--param", action="append", help="a named parameter, e.g. --param filter.cutoff=800")
    au.add_argument("-o", "--out")
    au.add_argument("--play", action="store_true")
    au.add_argument("--json", action="store_true")
    au.set_defaults(fn=cmd_audition)
    an = sub.add_parser("analyze", help="listen to a WAV: loudness, peaks, tempo, key, energy bands")
    an.add_argument("wav")
    an.add_argument("--json", action="store_true")
    an.set_defaults(fn=cmd_analyze)
    fi = sub.add_parser("fit", help="how to make a score last as long as a video")
    fi.add_argument("score")
    fi.add_argument("--seconds", type=float)
    fi.add_argument("--video")
    fi.add_argument("--json", action="store_true")
    fi.set_defaults(fn=cmd_fit)
    mc = sub.add_parser("mcp", help="run as an MCP server (stdio) for Claude and other AI tools")
    mc.add_argument("--out-dir", help="where rendered files go (default ~/Music/sloopsynth)")
    mc.set_defaults(fn=cmd_mcp)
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
