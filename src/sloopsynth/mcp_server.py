# SPDX-License-Identifier: GPL-3.0-only
"""sloopsynth as an MCP server (stdio): the same jobs as the command line, for Claude and other AI tools.

Claude Code:     claude mcp add sloopsynth -- uv --directory /path/to/sloopsynth run sloopsynth mcp
Claude Desktop:  "mcpServers": {"sloopsynth": {"command": "uv", "args": ["--directory", "/path/to/sloopsynth",
                                                "run", "sloopsynth", "mcp"]}}
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import __version__
from .engine import Engine, engine_index, find_preset, presets

INSTRUCTIONS = """sloopsynth renders music from a JSON score with the SLOOP 3 synth engine (194 factory sounds and kits).
Workflow for a video soundtrack:
1. list_sounds (by kind: BASS KEYS ORGAN PAD LEAD PLUCK STAB VOICE FX KIT) and audition the ones you consider.
2. Write a score (score_format explains it): tempo, key, tracks (sound, level, named parameters), sections with
   chords and parts (style block/strum/arp/root/root5/octave + rhythm grids, drum patterns), markers for cuts.
3. validate_score, then fit_to_video if it must match a video's length.
4. render (mix at -16 LUFS, stems optional, MIDI optional), then analyze the WAV and fix what it reports.
Tracks: up to 8. Times: "bar.beat" ("3.2" = bar 3 beat 2) or seconds ("12.4s")."""

app = MCPServer(name="sloopsynth", version=__version__, instructions=INSTRUCTIONS)
OUT = Path(os.environ.get("SLOOPSYNTH_OUT", "~/Music/sloopsynth")).expanduser()


def _out(name: str | None, default: str, suffix: str = ".wav") -> Path:
    if name:
        p = Path(name).expanduser()
        p = p if p.is_absolute() else OUT / p
    else:
        p = OUT / f"{default}-{time.strftime('%Y%m%d-%H%M%S')}{suffix}"
    if not p.suffix:
        p = p.with_suffix(suffix)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _score(score):
    if isinstance(score, str):
        s = score.strip()
        if s.startswith("{"):
            return json.loads(s)
        p = Path(s).expanduser()
        if p.suffix.lower() in (".mid", ".midi"):
            from .midi import read_midi
            return read_midi(p)
        return json.loads(p.read_text(encoding="utf-8"))
    return score


@app.tool()
def list_sounds(query: str = "", kind: str = "") -> list[dict]:
    """The factory sounds and drum kits. query filters by name or engine (e.g. "PAD", "BELL", "ANALOG");
    kind is one of BASS KEYS ORGAN PAD LEAD PLUCK STAB VOICE FX KIT."""
    q, k = query.strip().upper(), kind.strip().upper()
    return [{"name": p.name, "kind": p.kind, "engine": p.engine} for p in presets()
            if (not q or q in p.name or q == p.engine) and (not k or k == p.kind)]


@app.tool()
def describe(sound: str) -> dict:
    """Every named parameter of a sound: its current value, unit, range and what it does. Set any of them on a
    track in the score, e.g. "filter.cutoff": 800 or "amp.release": "1.2s"."""
    from .params import params_for
    p = find_preset(sound)
    eng = Engine()
    eng.sound(0, p.name)
    return {"sound": p.name, "kind": p.kind, "engine": p.engine,
            "params": [{"name": n, "value": q.value(eng.get_raw(0, q.k, q.lo, q.hi)), "unit": q.unit,
                        "range": q.range_text(), "about": q.help} for n, q in params_for(engine_index(p.engine)).items()]}


@app.tool()
def score_format() -> str:
    """How to write a score (the JSON that render takes), with an example."""
    here, repo = Path(__file__).resolve().parent, Path(__file__).resolve().parents[2]
    readme = next((p for p in (here / "docs" / "README.md", repo / "README.md") if p.exists()), None)
    text = readme.read_text(encoding="utf-8") if readme else ""
    m = re.search(r"## 樂譜 · Score.*?(?=\n## )", text, re.S)
    example = next((p for p in (here / "docs" / "sections.json", repo / "examples" / "sections.json") if p.exists()), None)
    ex = example.read_text(encoding="utf-8") if example else ""
    return (m.group(0) if m else "see README.md") + "\n\nA full example (examples/sections.json):\n" + ex


@app.tool()
def validate_score(score: dict | str) -> dict:
    """Check a score (a JSON object, or a path to a .json or .mid file) without rendering it. Returns its length,
    notes, tracks, sections and markers, or the error with where it is and how to fix it."""
    from .score import plan
    try:
        p = plan(_score(score))
    except (ValueError, KeyError, TypeError) as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "seconds": round(p.length, 3), "bars": p.bars, "notes": len(p.notes),
            "tracks": {n: t.sound for n, t in p.tracks.items()},
            "sections": [{"name": n, "bar": b, "at": round(s, 3)} for n, s, b in p.sections],
            "markers": p.markers, "warnings": p.warnings}


@app.tool()
def render(score: dict | str, out: str = "", lufs: float | None = -16.0, stems: bool = False, midi: bool = False,
           video: str = "", mux: bool = False, sample_rate: int = 48000) -> dict:
    """Render a score (JSON object, or a path to .json / .mid) to a 24-bit WAV. lufs sets the loudness (None: as
    it comes); stems adds one WAV per track; midi adds a .mid; video (a path) makes the music as long as the video
    when the score sets no length, and mux writes a copy of the video with the music. out: a file name or path
    (default: a new file in the output folder). Returns the paths, loudness, peaks, markers and warnings."""
    from .export import export
    s = _score(score)
    if video and "length" not in s:
        s = dict(s, length={"video": video})
    path = _out(out, "render")
    return export(s, path, sample_rate, 24, lufs, stems, path.with_suffix(".mid") if midi else None,
                  video if (video and mux) else None, source="mcp")


@app.tool()
def audition(sound: str, notes: str = "", params: dict | None = None, out: str = "") -> dict:
    """A few seconds of one sound. notes: "C4 E4 G4" in turn, "[C4 E4 G4]" together, or chords "Am7 Fmaj7";
    empty plays a phrase and a chord (a kit plays each drum, then a beat). params: named parameters to try,
    e.g. {"filter.cutoff": 600}. Listen with analyze, or play the WAV."""
    from .export import export
    from .tools import audition_score
    return export(audition_score(sound, notes or None, params), _out(out, "audition-" + sound.lower().replace(" ", "_")),
                  lufs=-18.0, source="mcp audition")


@app.tool()
def analyze(wav: str) -> dict:
    """Listen to a WAV: integrated loudness (LUFS) and loudness each second, true peak, clipped samples, tempo,
    key, how the energy splits into lows/mids/highs, silence at the ends, left/right balance."""
    from .analyze import analyze as run
    return run(Path(wav).expanduser())


@app.tool()
def fit_to_video(score: dict | str, video: str = "", seconds: float = 0.0) -> dict:
    """How to make a score last as long as a video (a path; or give seconds): the tempo that fits its bars, or
    how many bars fit at its tempo."""
    from .tools import fit
    from .video import duration
    if not (video or seconds):
        raise ValueError("give video or seconds")
    return fit(_score(score), seconds or duration(video))


@app.tool()
def export_midi(score: dict | str, out: str = "") -> dict:
    """Write a score's notes as a MIDI file (for GarageBand, Logic, any DAW)."""
    from .midi import write_midi
    from .score import plan
    return {"midi": str(write_midi(plan(_score(score)), _out(out, "score", ".mid")))}


@app.tool()
def import_midi(path: str, mapping: str = "") -> dict:
    """Read a MIDI file into a score to edit. mapping picks sounds: "1=bass:BASS GTR,10=drums:ACOUSTIC,3=skip"
    (keys: MIDI channel, t<N> MIDI track, or the track's name)."""
    from .midi import read_midi
    return read_midi(Path(path).expanduser(), mapping or None)


def main(out_dir: str | None = None):
    global OUT
    if out_dir:
        OUT = Path(out_dir).expanduser()
    app.run("stdio")
