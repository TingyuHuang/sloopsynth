# SPDX-License-Identifier: GPL-3.0-only
"""MIDI files: a score's plan → a .mid (for GarageBand, Logic, a DAW), and a .mid → a score.

Out: one MIDI track per score track, the drums on channel 10 as General MIDI drums, a program change that is close
to the sound's kind, the sections as markers. In: notes and velocities (pitch bend, controllers and sustain are not
read), each MIDI track and channel becomes a score track with a factory sound picked from its program (or `mapping`).
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import mido

from .engine import find_preset
from .notes import PADS, drum_pad
from .score import Plan

# the drum track's 16 sounds as General MIDI drum notes
PAD_GM = [36, 35, 38, 39, 42, 46, 44, 37, 40, 45, 50, 49, 51, 70, 63, 56]
assert len(PAD_GM) == len(PADS)
# the factory sound's kind → a General MIDI program, so that a DAW opens it with something close
KIND_GM = {"BASS": 33, "KEYS": 4, "ORGAN": 16, "PAD": 89, "LEAD": 81, "PLUCK": 46, "STAB": 61, "VOICE": 52, "FX": 99}
DEFAULT_KIT = "ACOUSTIC"


def _gm_sound(program: int) -> str:
    """a General MIDI program (0..127) → the nearest factory sound"""
    exact = {0: "GRAND PNO", 1: "GRAND PNO", 2: "M1 PIANO", 3: "DUSTY PNO", 4: "RHODES", 5: "DX RHODES", 6: "CLAV",
             7: "CLAV", 8: "CELESTA", 9: "GLOCKEN", 10: "MUSIC BOX", 11: "VIBES", 12: "MARIMBA", 13: "XYLOPHONE",
             14: "TUBE BELL", 15: "KOTO", 16: "JAZZ ORGAN", 17: "SOUL ORGAN", 18: "ROCK ORGAN", 19: "CHAPEL",
             20: "ACCORDION", 21: "ACCORDION", 22: "HARMONICA", 23: "ACCORDION", 24: "NYLON GTR", 25: "STEEL GTR",
             28: "MUTED GTR", 31: "GLASS BELL", 32: "UP BASS", 36: "FUNK BASS", 37: "FUNK BASS", 38: "SAW BASS",
             39: "FM BASS", 42: "CELLO BOW", 45: "STR PLUCK", 46: "HARP", 47: "TIMPANI", 52: "CHOIR AAH",
             53: "SOUL OOH", 54: "VOX PAD", 55: "HORN STAB", 62: "SYN BRASS", 63: "SYN BRASS", 72: "LOFI FLUTE",
             73: "LOFI FLUTE", 75: "PAN FLUTE", 80: "SQR LEAD", 81: "FAT LEAD", 84: "CZ LEAD", 85: "TALKBOX",
             87: "FAT LEAD", 88: "SOFT PAD", 89: "WARM PAD", 90: "PULSE PAD", 91: "CHOIR AAH", 92: "GLASS PAD",
             94: "VOX PAD", 95: "SAW PAD", 104: "SITAR", 105: "BANJO", 107: "KOTO", 108: "KALIMBA",
             112: "TUBE BELL", 113: "BELL TREE", 114: "STEEL DRUM", 115: "WOOD BLOCK", 116: "TIMPANI",
             117: "MEMB TOMS", 122: "OCEAN", 123: "WIND"}
    if program in exact:
        return exact[program]
    family = ["GRAND PNO", "VIBES", "DRAWBARS", "STEEL GTR", "BASS GTR", "ENSEMBLE", "ENSEMBLE", "BRASS SECT",
              "BRASS SECT", "LOFI FLUTE", "WAVE LEAD", "ATMOS PAD", "SHIMMER", "STEEL DRUM", "HAND DRUM", "NZ METAL"]
    return family[program // 8]


# ---------------------------------------------------------------- out

def write_midi(p: Plan, path, ppq: int = 480) -> Path:
    mid = mido.MidiFile(type=1, ticks_per_beat=ppq)
    beat = p.clock.beat

    def tick(sec):
        return int(round(sec / beat * ppq))

    num, den = (int(v) for v in p.meter.split("/"))
    conductor = mido.MidiTrack()
    conductor.append(mido.MetaMessage("track_name", name="sloopsynth", time=0))
    conductor.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(p.tempo), time=0))
    conductor.append(mido.MetaMessage("time_signature", numerator=num, denominator=den, time=0))
    ev = [(tick(at), mido.MetaMessage("marker", text=name, time=0)) for name, at, _ in p.sections]
    _flush(conductor, ev)
    mid.tracks.append(conductor)
    channels = [c for c in range(16) if c != 9]
    for i, t in enumerate(p.tracks.values()):
        trk = mido.MidiTrack()
        trk.append(mido.MetaMessage("track_name", name=f"{t.name} ({t.sound})", time=0))
        ch = 9 if t.drums else channels[i % len(channels)]
        if not t.drums:
            trk.append(mido.Message("program_change", channel=ch, program=KIND_GM.get(t.kind, 0), time=0))
        trk.append(mido.Message("control_change", channel=ch, control=7, value=max(0, min(127, round(t.level / 0.7 * 100))), time=0))
        trk.append(mido.Message("control_change", channel=ch, control=10, value=max(0, min(127, round((t.pan + 1) * 63.5))), time=0))
        ev = []
        for n in p.notes:
            if n.track != t.name:
                continue
            key = PAD_GM[n.key] if t.drums else n.key
            v = max(1, min(127, round(n.vel * 127)))
            a, b = tick(n.at), max(tick(n.at) + 1, tick(n.at + n.length))
            ev.append((a, mido.Message("note_on", channel=ch, note=key, velocity=v, time=0)))
            ev.append((b, mido.Message("note_off", channel=ch, note=key, velocity=0, time=0)))
        _flush(trk, ev)
        mid.tracks.append(trk)
    path = Path(path)
    mid.save(path)
    return path


def _flush(trk, ev):
    # at one tick: offs before ons (a repeated key restarts)
    ev.sort(key=lambda e: (e[0], 0 if e[1].type in ("note_off", "marker") else 1))
    now = 0
    for at, msg in ev:
        trk.append(msg.copy(time=at - now))
        now = at
    trk.append(mido.MetaMessage("end_of_track", time=0))


# ---------------------------------------------------------------- in

def parse_mapping(text) -> dict:
    """'1=bass:BASS GTR,10=drums:ACOUSTIC,3=skip' → {'1': ('bass', 'BASS GTR'), '3': None, ...}.
    A key is a MIDI channel (1..16), a MIDI track (t2), or a MIDI track's name."""
    out = {}
    if not text:
        return out
    items = text.items() if isinstance(text, dict) else (x.split("=", 1) for x in re.split(r",(?=[^,=]+=)", text))
    for k, v in items:
        k, v = str(k).strip(), str(v).strip()
        if v.lower() in ("skip", "-", "none", ""):
            out[k] = None
            continue
        name, _, sound = v.partition(":")
        if not sound:
            name, sound = "", name
        find_preset(sound)            # a wrong name stops here, with suggestions
        out[k] = (name.strip(), sound.strip())
    return out


def _fmt_time(beats: float, bpb: float) -> str:
    bar = int(beats // bpb)
    beat = round(beats - bar * bpb + 1, 4)
    if beat >= bpb + 1:
        bar, beat = bar + 1, 1.0
    s = f"{beat:.4f}".rstrip("0").rstrip(".")
    return f"{bar + 1}.{s}"


def read_midi(path, mapping=None) -> dict:
    """a .mid → a score (dict), ready for render() or to save as JSON and edit"""
    mid = mido.MidiFile(str(path))
    mapping = parse_mapping(mapping)
    ppq = mid.ticks_per_beat
    tempos, meter = [], None
    groups = defaultdict(list)          # (track index, channel) → [(tick, length, note, vel)]
    names, programs = {}, {}
    for ti, trk in enumerate(mid.tracks):
        now, held = 0, {}
        for msg in trk:
            now += msg.time
            if msg.type == "set_tempo":
                tempos.append((now, mido.tempo2bpm(msg.tempo)))
            elif msg.type == "time_signature" and meter is None:
                meter = f"{msg.numerator}/{msg.denominator}"
            elif msg.type == "track_name":
                names[ti] = msg.name.strip()
            elif msg.type == "program_change":
                programs.setdefault((ti, msg.channel), msg.program)
            elif msg.type == "note_on" and msg.velocity > 0:
                held.setdefault((msg.channel, msg.note), []).append((now, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                st = held.get((msg.channel, msg.note))
                if st:
                    t0, v = st.pop(0)
                    groups[(ti, msg.channel)].append((t0, now - t0, msg.note, v))
    distinct = sorted({round(b, 3) for _, b in tempos})
    tempo = tempos[0][1] if tempos else 120.0
    one_tempo = len(distinct) <= 1
    meter = meter or "4/4"
    num, den = (int(v) for v in meter.split("/"))
    bpb = num * 4.0 / den
    tempo_map = sorted(tempos) or [(0, 120.0)]

    def seconds(tick):
        sec, last_t, bpm = 0.0, 0, tempo_map[0][1] if tempo_map[0][0] == 0 else 120.0
        for t, b in tempo_map:
            if t >= tick:
                break
            sec += (t - last_t) / ppq * 60.0 / bpm
            last_t, bpm = t, b
        return sec + (tick - last_t) / ppq * 60.0 / bpm

    tracks, skipped = {}, 0
    for (ti, ch), notes in sorted(groups.items()):
        nm = names.get(ti, "")
        drums = ch == 9
        choice = None
        for key in (nm, f"t{ti}", str(ch + 1)):
            if key and key in mapping:
                choice = mapping[key]
                break
        else:
            m = re.match(r"^(.*?)\s*\(([^()]+)\)$", nm)       # "keys (RHODES)": as sloopsynth writes them
            try:
                choice = (m.group(1), find_preset(m.group(2)).name) if m else None
            except ValueError:
                choice = None
            choice = choice or ("", DEFAULT_KIT if drums else _gm_sound(programs.get((ti, ch), 0)))
        if choice is None:
            continue
        tname, sound = choice
        if not tname:            # a name of its own (a mapping that names a track merges into it)
            base = re.sub(r"[^a-z0-9]+", "_", nm.lower()).strip("_") or ("drums" if drums else f"ch{ch + 1}")
            tname, k = base, 2
            while tname in tracks:
                tname, k = f"{base}_{k}", k + 1
        spec = tracks.setdefault(tname, {"sound": sound, "notes": []})
        kit = find_preset(spec["sound"]).kind == "KIT"
        for t0, ln, note, v in notes:
            if kit:
                try:
                    drum_pad(note)
                except ValueError:
                    skipped += 1
                    continue
            if one_tempo:
                at, length = _fmt_time(t0 / ppq, bpb), f"{max(ln, 1) / ppq:.4f}".rstrip("0").rstrip(".") + "b"
            else:
                at, length = f"{seconds(t0):.4f}s", f"{max(seconds(t0 + ln) - seconds(t0), 0.005):.4f}s"
            spec["notes"].append([at, note if kit else _name(note), length, round(v / 127.0, 3)])
    if len(tracks) > 8:
        raise ValueError(f"the MIDI file has {len(tracks)} parts ({', '.join(tracks)}); the synth has 8 tracks. "
                         f"Leave some out or merge them with a mapping, e.g. --map \"3=skip,4=keys:RHODES\"")
    if not tracks:
        raise ValueError("the MIDI file has no notes")
    score = {"tempo": round(tempo, 3), "meter": meter, "tracks": tracks}
    if skipped:
        score["_note"] = f"{skipped} drum notes have no sound on the drum track and were left out"
    if not one_tempo:
        score["_note_tempo"] = "the tempo changes in this file: times are in seconds"
    return score


_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def _name(n: int) -> str:
    return f"{_NAMES[n % 12]}{n // 12 - 1}"
